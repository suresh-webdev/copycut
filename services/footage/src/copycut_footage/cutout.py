"""Cut-outs from the user's own footage (ADR 0004 item 5).

A cut-out layer draws only the subject of the clip its slot shows, at the same moment
(`cutout.continues`, checked by `CUTOUT_CONTINUITY`). The slot's needs say WHAT to cut out (the
cut-out's subject kind); the clip's stored descriptions say WHERE it is: the described frame in
the interval with the biggest box of that kind prompts SAM 2.1 (small, Apache-2.0, the
analyzer's pinned weights, offline), which tracks it both ways over the interval. The result is
a VP9 WebM with alpha (the format the renderer plays for cut-outs) at the clip's own resolution:
the original pixels, the matte scaled up. It is derived user media: it lives with the project's
media and follows the same retention.

People are segmented as a shape for compositing only: no face data, nothing identifying.
"""

from __future__ import annotations

import gc
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import torch

from .describe import Box, Description
from .fit import Labels, in_window, subjects_of

TIMEOUT_S = 900
_KIND = {"person": "person", "people": "people", "object": "object", "foreground": "any"}


@dataclass(frozen=True, slots=True)
class Job:
    layer_id: str
    asset_id: str
    in_ms: int  # in the clip, the same moment its slot shows at the cut-out's start
    out_ms: int
    prompt_ms: int  # the described frame the box comes from
    box: Box  # 0-1 of the frame


def plan(
    project: dict[str, Any], descriptions: dict[str, list[Description]], labels: Labels
) -> tuple[list[Job], list[str]]:
    """(jobs, layer ids that cannot be made): a cut-out needs its slot filled, the moment inside
    the clip, and a described frame showing a subject of its kind."""
    assets = {a["id"]: a for a in project["assets"]}
    by_slot = {
        la["slot"]["slotId"]: la for la in project["layers"]
        if la["type"] == "video_region" and "cutout" not in la
    }  # fmt: skip
    jobs: list[Job] = []
    unmade: list[str] = []
    for la in project["layers"]:
        cut = la.get("cutout")
        target = by_slot.get(cut.get("continues", "")) if cut else None
        if cut is None:
            continue
        src = target["slot"]["source"] if target is not None else None
        if target is None or src is None:
            unmade.append(la["id"])  # unlinked, or its slot was left empty
            continue
        offset = src["inMs"] - target["startMs"]
        in_ms, out_ms = la["startMs"] + offset, la["endMs"] + offset
        seen = in_window(descriptions.get(src["assetId"], []), in_ms, out_ms)
        best = max(
            ((d.t_ms, b) for d in seen
             for b in subjects_of(d, _KIND[cut["subject"]], labels, labels.separable_area)),
            key=lambda tb: (tb[1].x1 - tb[1].x0) * (tb[1].y1 - tb[1].y0), default=None,
        )  # fmt: skip
        if in_ms < 0 or out_ms > assets[src["assetId"]]["durationMs"] or best is None:
            unmade.append(la["id"])
            continue
        prompt_ms = min(max(best[0], in_ms), out_ms - 1)
        jobs.append(Job(la["id"], src["assetId"], in_ms, out_ms, prompt_ms, best[1]))
    return jobs, unmade


class Sam2Box:
    """SAM 2.1 video predictor from local weights, prompted with a box; never downloads."""

    def __init__(self, model_dir: Path) -> None:
        if not (model_dir / "model.safetensors").is_file():
            raise SystemExit("matcher: SAM 2.1 weights missing; run `make models` once")
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        import transformers  # network-capable: imported only once offline is forced

        transformers.logging.set_verbosity_error()  # type: ignore[no-untyped-call]
        transformers.utils.logging.disable_progress_bar()  # type: ignore[no-untyped-call]
        torch.manual_seed(0)
        self.device = "mps" if torch.backends.mps.is_available() else "cpu"
        model = transformers.Sam2VideoModel.from_pretrained(model_dir, local_files_only=True)
        self.model: Any = torch.nn.Module.to(torch.nn.Module.eval(model), self.device)
        self.processor = transformers.Sam2VideoProcessor.from_pretrained(
            model_dir, local_files_only=True
        )

    def track(self, frames: list[torch.Tensor], prompt_index: int, box: Box) -> list[torch.Tensor]:
        """Bool (H, W) mask per uint8 (H, W, 3) frame."""
        height, width = frames[0].shape[:2]
        session = self.processor.init_video_session(
            video=[f.numpy() for f in frames],
            inference_device=self.device,
            dtype=torch.float32,
            # frames (1024x1024 float32, ~12.6 MB each) and per-frame state stay in normal memory;
            # only the model runs on the GPU. On the GPU they took 15 GB on v4 and swapped.
            video_storage_device="cpu",
            inference_state_device="cpu",
            processing_device="cpu",
        )
        pixels = [box.x0 * width, box.y0 * height, box.x1 * width, box.y1 * height]
        self.processor.add_inputs_to_inference_session(
            inference_session=session, frame_idx=prompt_index, obj_ids=1, input_boxes=[[pixels]]
        )
        masks: dict[int, torch.Tensor] = {}
        with torch.no_grad():
            self.model(inference_session=session, frame_idx=prompt_index)
            for reverse in (False, True):
                for out in self.model.propagate_in_video_iterator(
                    session, start_frame_idx=prompt_index, reverse=reverse
                ):
                    full = self.processor.post_process_masks(  # type: ignore[no-untyped-call]
                        [out.pred_masks], original_sizes=[[height, width]], binarize=True
                    )[0]
                    masks[out.frame_idx] = full[0, 0].cpu().bool()
        del session  # each cut-out's session is freed, and the GPU cache with it (it grew per run)
        gc.collect()
        if self.device == "mps":
            torch.mps.empty_cache()
        return [masks[i] for i in range(len(frames))]


def read_frames(
    src: Path, in_ms: int, out_ms: int, fps: float, width: int, height: int
) -> list[torch.Tensor]:
    """The interval at `fps`, scaled to width x height, as uint8 (H, W, 3) frames."""
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{in_ms / 1000:.3f}", "-i", str(src),
           "-t", f"{(out_ms - in_ms) / 1000:.3f}", "-map", "0:v:0", "-an",
           "-vf", f"fps={fps},scale={width}:{height}:flags=area,format=rgb24",
           "-f", "rawvideo", "-"]  # fmt: skip
    raw = subprocess.run(cmd, capture_output=True, check=True, timeout=TIMEOUT_S).stdout
    size = width * height * 3
    return [
        torch.frombuffer(bytearray(raw[i : i + size]), dtype=torch.uint8).view(height, width, 3)
        for i in range(0, len(raw) - size + 1, size)
    ]


def write_alpha(
    src: Path, in_ms: int, out_ms: int, masks: list[torch.Tensor], fps: float, out: Path
) -> None:
    """The clip's own pixels over the interval with the matte (scaled up) as alpha → VP9 WebM."""
    mh, mw = masks[0].shape
    raw = b"".join(bytes((m.to(torch.uint8) * 255).flatten().tolist()) for m in masks)
    dur = f"{(out_ms - in_ms) / 1000:.3f}"
    graph = (
        f"[0:v]fps={fps},format=yuva420p[v];[1:v]format=gray[m0];"
        "[m0][v]scale2ref=flags=bilinear[m][v2];[v2][m]alphamerge,format=yuva420p[out]"
    )
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y",
           "-ss", f"{in_ms / 1000:.3f}", "-t", dur, "-i", str(src),
           "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{mw}x{mh}", "-r", str(fps), "-i", "-",
           "-filter_complex", graph, "-map", "[out]", "-an", "-t", dur,
           "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-crf", "12", "-b:v", "0",
           "-auto-alt-ref", "0", str(out)]  # fmt: skip
    subprocess.run(cmd, input=raw, check=True, timeout=TIMEOUT_S)


def sam_size(width: int, height: int, long_side: int) -> tuple[int, int]:
    """Even (w, h) with the longer side `long_side`, aspect kept."""
    s = long_side / max(width, height)
    return max(2, round(width * s / 2) * 2), max(2, round(height * s / 2) * 2)


def fill_cutouts(
    project: dict[str, Any], public: Path, descriptions: dict[str, list[Description]],
    labels: Labels, sam: Sam2Box, long_side: int,
) -> tuple[int, list[str]]:  # fmt: skip
    """Make every plannable cut-out and fill its layer; returns (made, layer ids not made)."""
    jobs, unmade = plan(project, descriptions, labels)
    assets = {a["id"]: a for a in project["assets"]}
    fps = float(project["meta"]["fps"])
    layers = {la["id"]: la for la in project["layers"]}
    for job in jobs:
        clip = assets[job.asset_id]
        w, h = sam_size(clip["width"], clip["height"], long_side)
        frames = read_frames(public / clip["uri"], job.in_ms, job.out_ms, fps, w, h)
        if not frames:
            unmade.append(job.layer_id)
            continue
        at = min(len(frames) - 1, round((job.prompt_ms - job.in_ms) * fps / 1000))
        masks = sam.track(frames, at, job.box)
        alpha_id = f"{job.layer_id}_alpha"
        uri = f"{alpha_id}.webm"
        write_alpha(public / clip["uri"], job.in_ms, job.out_ms, masks, fps, public / uri)
        project["assets"].append({
            "id": alpha_id, "kind": "video", "durationMs": job.out_ms - job.in_ms,
            "width": clip["width"], "height": clip["height"], "fps": fps, "uri": uri,
            "alpha": True, "derivedFrom": {"assetId": job.asset_id, "offsetMs": job.in_ms},
        })  # fmt: skip
        layers[job.layer_id]["slot"]["source"] = {
            "assetId": alpha_id,
            "inMs": 0,
            "outMs": job.out_ms - job.in_ms,
        }
    return len(jobs) - sum(1 for j in jobs if j.layer_id in unmade), unmade
