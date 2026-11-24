"""Cut-outs from the user's own footage (ADR 0004 item 5).

A cut-out layer draws only the subject of the clip its slot shows, at the same moment
(`cutout.continues`, checked by `CUTOUT_CONTINUITY`). The slot's needs say WHAT to cut out (the
cut-out's subject kind); the clip's stored descriptions say WHERE it is: the described frame in
the interval with the biggest box of that kind prompts SAM 2.1 (small, Apache-2.0, the
analyzer's pinned weights, offline), which tracks it both ways over the interval. The result is
a VP9 WebM with alpha (the format the renderer plays for cut-outs) at the clip's own resolution:
the original pixels, the matte scaled up. It is derived user media: it lives with the project's
media and follows the same retention.
"""

from __future__ import annotations

import gc
import os
import statistics
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import torch

from copycut_schema.presets import expand_layer
from copycut_schema.stabilization import trim_stabilization

from .cutout_context import (
    context_mismatch,
    lead_boxes,
    lead_span,
    needs_no_person,
    subject_height,
)
from .describe import Box, Description
from .fit import Labels, in_window, subjects_of

TIMEOUT_S = 900


@dataclass(frozen=True, slots=True)
class Job:
    layer_id: str
    asset_id: str
    in_ms: int  # in the clip, the same moment its slot shows at the cut-out's start
    out_ms: int
    prompt_ms: int  # the described frame the box comes from
    box: Box  # 0-1 of the frame


def _person_elsewhere(
    project: dict[str, Any], cut: dict[str, Any], descriptions: dict[str, list[Description]],
    labels: Labels,
) -> bool:  # fmt: skip
    """A shot on screen with the cut-out that had no person in the reference shows one in the
    user's footage: a cut-out person over it reads as the same person twice (a pre-roll over
    another snorkel shot did). Boxes labelled "person" only; nothing identifies who. The same
    rule as the matcher's clean-plate preference (`needs_no_person`)."""
    for la in project["layers"]:
        span = needs_no_person(la, cut)
        src = la["slot"].get("source") if span is not None else None
        if span is None or src is None:
            continue
        shift = src["inMs"] - la["startMs"]
        seen = in_window(descriptions.get(src["assetId"], []), span[0] + shift, span[1] + shift)
        if any(subjects_of(d, "person", labels, labels.min_area) for d in seen):
            return True
    return False


def plan(
    project: dict[str, Any], descriptions: dict[str, list[Description]], labels: Labels
) -> tuple[list[Job], dict[str, str]]:
    """(jobs, layer id → why it cannot be made): a cut-out needs its slot filled, the moment
    inside the clip, a described frame showing a subject of its kind, and no person already in
    the other shots on screen with it, or firmly incompatible settings."""
    assets = {a["id"]: a for a in project["assets"]}
    by_slot = {
        la["slot"]["slotId"]: la for la in project["layers"]
        if la["type"] == "video_region" and "cutout" not in la
    }  # fmt: skip
    jobs: list[Job] = []
    unmade: dict[str, str] = {}
    for la in project["layers"]:
        cut = la.get("cutout")
        target = by_slot.get(cut.get("continues", "")) if cut else None
        if cut is None:
            continue
        src = target["slot"]["source"] if target is not None else None
        if target is None or src is None:
            unmade[la["id"]] = "no_slot" if cut.get("continues") else "unlinked"
            continue
        offset = src["inMs"] - target["startMs"]
        in_ms, out_ms = la["startMs"] + offset, la["endMs"] + offset
        lo, hi = lead_span(la, target)  # the same moment the matcher checked
        sample_end = src["inMs"] + hi
        seen = in_window(descriptions.get(src["assetId"], []), src["inMs"] + lo, sample_end)
        asset = assets[src["assetId"]]
        sized = asset.get("width") and asset.get("height")  # optional in the schema
        height = subject_height(
            la, project["meta"]["width"] / project["meta"]["height"],
            asset["width"] / asset["height"], src.get("crop"),
        ) if sized else None  # fmt: skip
        boxes = [(d.t_ms, b) for d in seen for b in lead_boxes(d, la, target, labels, height)]
        best = max(
            boxes,
            key=lambda tb: (tb[1].x1 - tb[1].x0) * (tb[1].y1 - tb[1].y0), default=None,
        )  # fmt: skip
        if in_ms < 0 or out_ms > asset["durationMs"] or best is None:
            small = best is None and any(lead_boxes(d, la, target, labels) for d in seen)
            unmade[la["id"]] = "small_subject" if small else "no_subject"
            continue
        if cut["subject"] in ("person", "people"):
            if _person_elsewhere(project, la, descriptions, labels):
                unmade[la["id"]] = "doubled"
                continue
            if context_mismatch(project, la, target, descriptions, in_ms, out_ms):
                unmade[la["id"]] = "context_mismatch"
                continue
        prompt_ms = min(max(best[0], in_ms), sample_end - 1)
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


@dataclass(frozen=True, slots=True)
class MatteRules:
    min_inside_share: float  # share of the mask inside the subject's (widened) box
    box_margin: float  # the box widened by this share of its size on each side
    min_box_fill: float  # mask area / box area, at least ...
    max_box_fill: float  # ... and at most
    stable_share: float  # share of frames whose area stays within 0.3x-3x of the prompt frame's
    max_border_share: float  # maximum fraction of one frame edge taken by the subject


def matte_ok(masks: list[torch.Tensor], at: int, box: Box, rules: MatteRules) -> bool:
    """Pure: does the tracked mask look like the subject? On the prompt frame it must sit mostly
    inside the subject's box and fill a sensible share of it, and its size must not jump around
    from frame to frame. A trip boat clip gave a mask of sea, hull and sky that became a white
    blob over the opening; a snorkel cut-out took waves with it."""
    m = masks[at]
    h, w = m.shape
    area = float(m.sum())
    bw, bh = (box.x1 - box.x0) * w, (box.y1 - box.y0) * h
    if area == 0 or bw <= 0 or bh <= 0:
        return False
    x0, x1 = (
        max(0, int((box.x0 * w) - rules.box_margin * bw)),
        min(w, int(box.x1 * w + rules.box_margin * bw) + 1),
    )
    y0, y1 = (
        max(0, int((box.y0 * h) - rules.box_margin * bh)),
        min(h, int(box.y1 * h + rules.box_margin * bh) + 1),
    )
    inside = float(m[y0:y1, x0:x1].sum()) / area
    fill = area / (bw * bh)
    steady = sum(1 for k in masks if 0.3 * area <= float(k.sum()) <= 3 * area) / len(masks)
    border = max(
        float(edge.float().mean()) for k in masks for edge in (k[0, :], k[-1, :], k[:, 0], k[:, -1])
    )
    return (
        inside >= rules.min_inside_share
        and rules.min_box_fill <= fill <= rules.max_box_fill
        and steady >= rules.stable_share
        and border <= rules.max_border_share
    )


def matte_height(masks: list[torch.Tensor], height: Callable[[Box], float]) -> float:
    """Pure: the subject's median on-screen height over the cut-out's frames, from each mask's
    bounding box (an empty frame counts as 0). The stored descriptions are sparse (v26's trail
    sample was 1.7 s from the cut-out), the masks are the frames actually shown."""
    heights = []
    for m in masks:
        rows = torch.nonzero(m.any(dim=1)).flatten()
        cols = torch.nonzero(m.any(dim=0)).flatten()
        if len(rows) == 0:
            heights.append(0.0)
            continue
        h, w = m.shape
        box = Box("mask", int(cols[0]) / w, int(rows[0]) / h, (int(cols[-1]) + 1) / w,
                  (int(rows[-1]) + 1) / h)  # fmt: skip
        heights.append(height(box))
    return float(statistics.median(heights)) if heights else 0.0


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
    labels: Labels, sam: Sam2Box, long_side: int, rules: MatteRules,
    describe: Callable[[int, torch.Tensor], Description] | None = None,
) -> tuple[int, dict[str, str]]:  # fmt: skip
    """Fill the plannable cut-outs that pass `matte_ok` and return counts and omission reasons.
    With `describe`, the subject is chosen on the first frame the cut-out shows: the stored
    descriptions are 2 s apart, and a box from another moment prompted SAM onto a bush (v26)."""
    jobs, unmade = plan(project, descriptions, labels)
    assets = {a["id"]: a for a in project["assets"]}
    fps = float(project["meta"]["fps"])
    layers = {la["id"]: la for la in project["layers"]}
    for job in jobs:
        clip = assets[job.asset_id]
        w, h = sam_size(clip["width"], clip["height"], long_side)
        frames = read_frames(public / clip["uri"], job.in_ms, job.out_ms, fps, w, h)
        if not frames:
            unmade[job.layer_id] = "no_subject"
            continue
        layer = layers[job.layer_id]
        anchor = next((la for la in layers.values()
                       if la.get("slot", {}).get("slotId") == layer["cutout"].get("continues")),
                      None)  # fmt: skip
        anchor_source = anchor["slot"]["source"] if anchor else None
        on_screen = subject_height(
            layer, project["meta"]["width"] / project["meta"]["height"],
            clip["width"] / clip["height"], (anchor_source or {}).get("crop"),
        )  # fmt: skip
        at, box = min(len(frames) - 1, round((job.prompt_ms - job.in_ms) * fps / 1000)), job.box
        if describe is not None and anchor is not None:
            at = min(1, len(frames) - 1)  # as the reference's subjectBox was measured
            seen = describe(job.in_ms, frames[at])
            fresh = lead_boxes(seen, layer, anchor, labels, on_screen)
            if not fresh:
                small = bool(lead_boxes(seen, layer, anchor, labels))
                unmade[job.layer_id] = "small_subject" if small else "no_subject"
                continue
            box = max(fresh, key=lambda b: (b.x1 - b.x0) * (b.y1 - b.y0))
        masks = sam.track(frames, at, box)
        held = layer.get("timeMap")
        clipped_hold = held and any(
            float(edge.float().mean()) > 0.025
            for edge in (masks[0][0, :], masks[0][:, 0], masks[0][:, -1])
        )
        if clipped_hold or not matte_ok(masks, at, box, rules):
            unmade[job.layer_id] = "bad_matte"
            continue
        ref = layer["cutout"].get("subjectBox")
        if ref is not None and matte_height(masks, on_screen) < labels.subject_scale_min * ref["h"]:
            unmade[job.layer_id] = "small_subject"
            continue
        alpha_id = f"{job.layer_id}_alpha"
        uri = f"{alpha_id}.webm"
        write_alpha(public / clip["uri"], job.in_ms, job.out_ms, masks, fps, public / uri)
        project["assets"].append({
            "id": alpha_id, "kind": "video", "durationMs": job.out_ms - job.in_ms,
            "width": clip["width"], "height": clip["height"], "fps": fps, "uri": uri,
            "alpha": True, "derivedFrom": {"assetId": job.asset_id, "offsetMs": job.in_ms},
        })  # fmt: skip
        layer["slot"]["source"] = {
            "assetId": alpha_id,
            "inMs": 0,
            "outMs": job.out_ms - job.in_ms,
        }
        if anchor is not None and anchor["geometry"].get("sourceTurn"):
            layer["geometry"].setdefault("sourceTurn", anchor["geometry"]["sourceTurn"])
        if (
            anchor is not None
            and anchor_source
            and "crop" in anchor_source
            and layer["geometry"].get("fit", "cover") == anchor["geometry"].get("fit", "cover")
        ):
            layer["slot"]["source"]["crop"] = anchor_source["crop"]
        if (
            anchor_source
            and anchor_source.get("stabilize")
            and layer["geometry"].get("fit", "cover") == "cover"
        ):
            start = job.in_ms - anchor_source["inMs"]
            end = job.out_ms - anchor_source["inMs"]
            layer["slot"]["source"]["stabilize"] = trim_stabilization(
                anchor_source["stabilize"], start, end
            )
    return len(jobs) - sum(1 for j in jobs if j.layer_id in unmade), unmade


def subject_lead_ms(layer: dict[str, Any], fps: float, flash_ms: int) -> int:
    """Duration available to reveal the incoming subject before a full-frame cut."""
    rect = layer["geometry"]["keyframes"][0]
    if (rect["x"], rect["y"], rect["w"], rect["h"]) != (0, 0, 1, 1):
        return 0
    for use in layer.get("presets", []):
        duration = use["toMs"]
        if (
            use["name"] == "negative"
            and use["fromMs"] == 0
            and duration <= min(flash_ms, layer["startMs"])
            and round(duration * fps / 1000) >= 3
        ):
            return int(duration)
    return 0


def adapt_negative_flashes(
    project: dict[str, Any],
    descriptions: dict[str, list[Description]],
    labels: Labels,
    flash_ms: int,
) -> int:
    """Replace short inversion cues on matched footage with a subject lead-in or a clean cut."""
    regions = [la for la in project["layers"] if la["type"] == "video_region"]
    ids = {la["id"] for la in project["layers"]} | {la["slot"]["slotId"] for la in regions}
    made = 0
    for la in regions:
        if "cutout" in la:
            continue
        uses = la.get("presets", [])
        flashes = [
            u for u in uses if u["name"] == "negative" and u["toMs"] - u["fromMs"] <= flash_ms
        ]
        if not flashes:
            continue
        duration = subject_lead_ms(la, project["meta"]["fps"], flash_ms)
        remaining = [u for u in uses if u not in flashes]
        la.get("tracks", {}).pop("invert", None)
        if remaining:
            la["presets"] = remaining
            expand_layer(project, la)
        else:
            la.pop("presets")
        if not la.get("tracks"):
            la.pop("tracks", None)

        end = la["startMs"]
        start = end - duration
        source = la["slot"].get("source")
        if not source or not duration:
            continue
        key = la["geometry"]["keyframes"][0]
        under = [r for r in regions if r["startMs"] < end and r["endMs"] > start]
        if len(under) != 1 or under[0]["startMs"] > start or under[0]["endMs"] != end:
            continue
        if not under[0]["slot"].get("source") or source["inMs"] < duration:
            continue
        if any(r.get("cutout", {}).get("continues") == la["slot"]["slotId"] for r in regions):
            continue
        seen = in_window(
            descriptions.get(source["assetId"], []), source["inMs"] - duration, source["inMs"]
        )
        kind = next(
            (
                kind
                for kind in ("person", "object")
                if any(subjects_of(d, kind, labels, labels.separable_area) for d in seen)
            ),
            None,
        )
        if kind is None:
            continue
        name = f"lead_{la['id']}"
        if name in ids or len(name + "_alpha") > 64:
            continue
        # A sharp subject carried across the cut must land at the same scale and focus.
        zoom = [u for u in remaining if u["name"] == "zoom_blur_in" and u["fromMs"] == 0]
        if zoom:
            la["presets"] = [u for u in remaining if u not in zoom]
            for prop in ("scale", "blur"):
                la.get("tracks", {}).pop(prop, None)
            expand_layer(project, la)
            if not la["presets"]:
                la.pop("presets")
            if not la.get("tracks"):
                la.pop("tracks", None)
        ids.add(name)
        rect = {k: key[k] for k in ("x", "y", "w", "h")}
        project["layers"].append(
            {
                "id": name,
                "type": "video_region",
                "startMs": start,
                "endMs": end,
                "zIndex": under[0].get("zIndex", 0) + 1,
                "geometry": {
                    "fit": "cover",
                    "keyframes": [
                        {"tMs": 0, **rect, "opacity": 0, "ease": "linear"},
                        {"tMs": duration, **rect, "opacity": 1, "ease": "linear"},
                    ],
                },
                "slot": {
                    "slotId": name,
                    "signature": {
                        "minContinuousMs": duration,
                        "refFrames": la["slot"].get("signature", {}).get("refFrames", []),
                    },
                    "source": None,
                },
                "cutout": {"subject": kind, "continues": la["slot"]["slotId"]},
                "effects": [
                    e
                    for e in la.get("effects", [])
                    if e["type"] in ("color_correct", "color_grade")
                ],
            }
        )
        made += 1
    return made
