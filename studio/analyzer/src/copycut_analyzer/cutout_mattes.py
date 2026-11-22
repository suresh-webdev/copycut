"""Subject mattes for cut-out layers: SAM 2.1 video masks and the matte video (cutouts.py).

SAM 2.1 (small, Apache-2.0) is prompted with the cut-out's event area as a MASK on one frame and
propagated both ways over the layer's frames (mask prompts beat box + points clearly on the
benchmark: 0.76 vs 0.40 IoU on the hikers). Frames where the subject's own area did not change
reuse the last mask, so a held, locked-off subject costs one frame, not the whole span.
Weights load from the local model dir only; analysis never touches the network (§10).
"""

from __future__ import annotations

import gc
import os
import subprocess
from pathlib import Path
from typing import Any, Protocol

import torch
import torch.nn.functional as F

TIMEOUT_S = 600


class Segmenter(Protocol):
    def track(
        self, frames: list[torch.Tensor], prompt_index: int, prompt: torch.Tensor
    ) -> list[torch.Tensor]:
        """Bool (H, W) mask per frame of uint8 (H, W, 3) frames, prompted with a mask."""
        ...


def _share(mask: torch.Tensor, within: torch.Tensor) -> float:
    n = int(within.sum())
    return float((mask & within).sum()) / n if n else 0.0


def keyframes_to_run(
    frames: torch.Tensor, area: torch.Tensor, seed_index: int, cfg: dict[str, Any]
) -> list[int]:
    """Frames the segmenter must see: the first, the prompt frame, and every frame where the
    subject's own area changed since the last frame kept (others reuse that frame's mask).
    A held subject stays put while other footage changes around it: one mask serves it all."""
    keep = [0]
    for i in range(1, frames.shape[0]):
        delta = (frames[i].to(torch.int16) - frames[keep[-1]].to(torch.int16)).abs().amax(-1)
        if i == seed_index or _share(delta > cfg["pixel_change"], area) > cfg["dedupe_share"]:
            keep.append(i)
    return keep


def segment(
    frames: torch.Tensor, area: torch.Tensor, seed_index: int, segmenter: Segmenter,
    cfg: dict[str, Any],
) -> tuple[list[torch.Tensor], int]:  # fmt: skip
    """Mask per frame of `frames` (a cut-out's span at segmenter resolution), and how many
    frames the segmenter actually ran on."""
    keep = keyframes_to_run(
        F.interpolate(frames.permute(0, 3, 1, 2).float(), size=area.shape, mode="area")
        .round().to(torch.uint8).permute(0, 2, 3, 1),
        area, seed_index, cfg,
    )  # fmt: skip
    prompt = F.interpolate(area.float()[None, None], size=frames.shape[1:3], mode="nearest")[0, 0]
    masks = segmenter.track([frames[i] for i in keep], keep.index(seed_index), prompt > 0.5)
    out, k = [], 0
    for i in range(frames.shape[0]):
        while k + 1 < len(keep) and keep[k + 1] <= i:
            k += 1
        out.append(masks[k])
    return out, len(keep)


class Sam2Video:
    """SAM 2.1 video predictor from local weights; never downloads (§10)."""

    def __init__(self, model_dir: Path) -> None:
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        import transformers  # heavy and network-capable: import only once offline is forced

        transformers.logging.set_verbosity_error()  # type: ignore[no-untyped-call]
        transformers.utils.logging.disable_progress_bar()  # type: ignore[no-untyped-call]
        torch.manual_seed(0)
        self.device = "mps" if torch.backends.mps.is_available() else "cpu"
        model = transformers.Sam2VideoModel.from_pretrained(model_dir, local_files_only=True)
        self.model: Any = torch.nn.Module.to(torch.nn.Module.eval(model), self.device)
        self.processor = transformers.Sam2VideoProcessor.from_pretrained(
            model_dir, local_files_only=True
        )

    def track(
        self, frames: list[torch.Tensor], prompt_index: int, prompt: torch.Tensor
    ) -> list[torch.Tensor]:
        return self._track(frames, prompt_index, [1], {"input_masks": prompt.to(torch.float32)})

    def track_boxes(
        self, frames: list[torch.Tensor], prompt_index: int, boxes: list[list[int]]
    ) -> list[torch.Tensor]:
        """Track each grounded person and return the union of their pixel mattes."""
        return self._track(frames, prompt_index, list(range(1, len(boxes) + 1)), {
            "input_boxes": [boxes],
        })  # fmt: skip

    def _track(
        self, frames: list[torch.Tensor], prompt_index: int, objects: list[int],
        prompts: dict[str, Any],
    ) -> list[torch.Tensor]:  # fmt: skip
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
        self.processor.add_inputs_to_inference_session(
            inference_session=session, frame_idx=prompt_index, obj_ids=objects, **prompts,
        )  # fmt: skip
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
                    masks[out.frame_idx] = full[:, 0].any(0).cpu().bool()
        del session  # each cut-out's session is freed, and the GPU cache with it (it grew per run)
        gc.collect()
        if self.device == "mps":
            torch.mps.empty_cache()
        return [masks[i] for i in range(len(frames))]


def write_matte(
    path: Path, mattes: dict[int, torch.Tensor], frames: int, crop: tuple[int, int, int, int],
    size: tuple[int, int], fps: int,
) -> None:  # fmt: skip
    """Grey matte video at the reference size: subject 255, elsewhere 0 (lossless FFV1)."""
    x, y, w, h = crop
    mh, mw = next(iter(mattes.values())).shape
    blank = bytes(mw * mh)
    raw = b"".join(
        bytes((mattes[f].to(torch.uint8) * 255).flatten().tolist()) if f in mattes else blank
        for f in range(frames)
    )
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray",
           "-s", f"{mw}x{mh}", "-r", str(fps), "-i", "-",
           "-vf", f"scale={w}:{h}:flags=bilinear,pad={size[0]}:{size[1]}:{x}:{y}:black",
           "-c:v", "ffv1", "-pix_fmt", "gray", str(path)]  # fmt: skip
    subprocess.run(cmd, input=raw, check=True, timeout=TIMEOUT_S)
