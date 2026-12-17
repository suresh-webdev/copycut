"""Conservative subject prompt selection from three object-detection samples."""

import gc
import math
import subprocess
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np

W, H = 640, 360
LABELS = {
    "person": "person",
    "man": "person",
    "woman": "person",
    "boy": "person",
    "girl": "person",
    "car": "vehicle",
    "vehicle": "vehicle",
    "bus": "vehicle",
    "train": "vehicle",
    "boat": "vehicle",
    "bicycle": "vehicle",
    "motorcycle": "vehicle",
    "truck": "vehicle",
    "horse": "animal",
    "dog": "animal",
    "cat": "animal",
    "sculpture": "sculpture",
    "bronze sculpture": "sculpture",
    "statue": "sculpture",
}


def area(b: list[float]) -> float:
    return max(0, b[2] - b[0]) * max(0, b[3] - b[1])


def overlap(a: list[float], b: list[float]) -> float:
    it = area([max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])])
    return it / max(1, area(a) + area(b) - it)


def usable(
    row: dict[str, Any], size: tuple[int, int], anchor: bool = False
) -> tuple[str, list[float]] | None:
    width, height = size
    a = row["xyxy"]
    kind = LABELS.get(row["label"].strip().casefold())
    min_area = 0.039 if kind == "person" else 0.024
    if not kind or not min_area <= area(a) / (width * height) <= (
        0.72 if kind == "sculpture" else 0.44
    ):
        return None
    if a[0] < 0.018 * width or a[2] > 0.982 * width or a[1] < 0.025 * height:
        return None
    if anchor and a[3] > (0.982 if kind == "person" else 0.975) * height:
        return None
    return kind, a


def select(rows: list[dict[str, Any]], size: tuple[int, int] = (W, H)) -> dict[str, Any]:
    width, height = size
    choices = []
    lo, mid, hi = rows
    for row in mid["boxes"]:
        found = usable(row, size, anchor=True)
        if not found:
            continue
        kind, b = found
        scores = [
            max(
                (
                    overlap(b, ok[1])
                    for d in sample["boxes"]
                    if (ok := usable(d, size)) and ok[0] == kind
                ),
                default=0.0,
            )
            for sample in (lo, hi)
        ]
        if min(scores) < 0.55:
            continue
        area_fraction = area(b) / (width * height)
        central = 1 - abs((b[0] + b[2]) / (2 * width) - 0.5) * 0.65
        choices.append((area_fraction * central * min(scores), kind, b))
    choices.sort(reverse=True)
    if not choices:
        return {"status": "no_stable_subject", "boxes": []}
    score, kind, b = choices[0]
    selected = [b]
    for other, k, a in choices[1:]:
        if overlap(a, b) > 0.28:
            continue
        central_gap = abs((a[0] + a[2] - b[0] - b[2]) / (2 * max(width, height)))
        if k == "person" and kind == "person" and central_gap < 0.22 and other > 0.40 * score:
            if len(selected) == 2:
                return {"status": "ambiguous_group", "boxes": []}
            selected.append(a)
        elif other > 0.75 * score:
            return {"status": "ambiguous_subject", "boxes": []}

    def padded(a: list[float]) -> list[int]:
        dx = (a[2] - a[0]) * 0.015 + 3
        dy = (a[3] - a[1]) * 0.03 + 3
        if a[2] - a[0] > 0.85 * width:
            dx = dy = 3
        return [
            max(0, math.floor(a[0] - dx)),
            max(0, math.floor(a[1] - dy)),
            min(width - 1, math.ceil(a[2] + dx)),
            min(height - 1, math.ceil(a[3] + dy)),
        ]

    return {
        "status": "selected",
        "family": kind,
        "frame": mid["frame"],
        "boxes": [padded(a) for a in selected],
    }


def detection_frames(count: int) -> tuple[int, int, int]:
    """Sample chronologically, preserving the proven 2/4/6 window for longer spans."""
    if count < 3:
        raise ValueError("subject selection needs at least three frames")
    anchor = min(4, (count - 1) // 2 if count < 7 else count - 3)
    step = min(2, anchor, count - 1 - anchor)
    return anchor - step, anchor, anchor + step


FrameReader = Callable[[Path, int, int], np.ndarray | None]


def make_masker(
    models: Path,
    read_frames: FrameReader,
    size: tuple[int, int] = (W, H),
    diagnostics: dict[str, Any] | None = None,
) -> Callable[[Path, int, int], list[np.ndarray] | None]:
    """Load pinned local models only after geometry, timing and media checks pass."""
    width, height = size

    def record(reason: str, subject_count: int | None = None) -> None:
        if diagnostics is not None:
            diagnostics["maskStatus"] = reason
            if subject_count is not None:
                diagnostics["subjectCount"] = subject_count

    def run(path: Path, offset: int, count: int) -> list[np.ndarray] | None:
        import hashlib
        import tomllib

        cfg = (
            Path(__file__).resolve().parents[2]
            / "analyzer/src/copycut_analyzer/analyzer_config.toml"
        )
        pins = tomllib.loads(cfg.read_text())["models"]
        for name in ("florence2", "edgetam"):
            folder = models / name
            for f, checksum in pins[name]["sha256"].items():
                try:
                    with (folder / f).open("rb") as file:
                        if hashlib.file_digest(file, "sha256").hexdigest() != checksum:
                            record("model_checksum_mismatch")
                            return None
                except OSError:
                    record("model_file_unavailable")
                    return None
        try:
            frames = read_frames(path, offset, count)
        except (OSError, ValueError, subprocess.SubprocessError):
            record("frame_sampling_failed")
            return None
        if frames is None or frames.shape != (count, height, width, 3):
            record("frame_sampling_failed")
            return None
        import torch

        from copycut_footage.describe import Florence

        torch.set_num_threads(2)
        det = Florence(models / "florence2", 1)
        sample_frames = detection_frames(count)
        anchor = sample_frames[1]
        rows = []
        for i in sample_frames:
            boxes = det._run("<OD>", torch.from_numpy(frames[i]))
            if not isinstance(boxes, dict):
                record("invalid_detector_output")
                return None
            rows.append(
                {
                    "frame": i,
                    "boxes": [
                        {"label": name, "xyxy": box}
                        for name, box in zip(boxes["labels"], boxes["bboxes"], strict=True)
                    ],
                }
            )
        plan = select(rows, size)
        del det
        gc.collect()
        if torch.backends.mps.is_available():
            torch.mps.empty_cache()
        if plan["status"] != "selected":
            record(plan["status"])
            return None
        from transformers import EdgeTamVideoModel, Sam2VideoProcessor

        model: Any = EdgeTamVideoModel.from_pretrained(models / "edgetam", local_files_only=True)
        model.eval()
        proc: Any = Sam2VideoProcessor.from_pretrained(models / "edgetam", local_files_only=True)
        outputs = {}
        with torch.inference_mode():
            session = proc.init_video_session(
                video=list(frames),
                inference_device="cpu",
                video_storage_device="cpu",
                inference_state_device="cpu",
                processing_device="cpu",
                dtype=torch.float32,
            )
            proc.add_inputs_to_inference_session(
                inference_session=session,
                frame_idx=anchor,
                obj_ids=list(range(1, len(plan["boxes"]) + 1)),
                input_boxes=[plan["boxes"]],
            )
            for reverse in (False, True):
                for out in model.propagate_in_video_iterator(
                    session, start_frame_idx=anchor, reverse=reverse
                ):
                    masks = proc.post_process_masks(
                        [out.pred_masks], original_sizes=[[height, width]], binarize=False
                    )[0]
                    outputs[out.frame_idx] = masks.float().cpu().reshape(-1, height, width).numpy()
        masks = checked_masks(outputs, count, plan["boxes"], size)
        record("tracked" if masks is not None else "unstable_mask", len(plan["boxes"]))
        return masks

    def apply(path: Path, offset: int, count: int) -> list[np.ndarray] | None:
        import os

        if diagnostics is not None:
            diagnostics.pop("maskStatus", None)
            diagnostics.pop("subjectCount", None)
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        try:
            return run(path, offset, count)
        except (RuntimeError, ValueError, OSError, ImportError, subprocess.SubprocessError):
            record("model_execution_failed")
            return None

    return apply


def checked_masks(
    outputs: dict[int, np.ndarray],
    count: int,
    boxes: list[list[int]],
    size: tuple[int, int] = (W, H),
) -> list[np.ndarray] | None:
    width, height = size
    if set(outputs) != set(range(count)):
        return None
    binary = []
    for i in range(count):
        logits = outputs[i]
        if logits.shape != (len(boxes), height, width) or not np.isfinite(logits).all():
            return None
        parts = logits > 0
        for part in parts:
            _, x = np.where(part)
            if (
                not len(x)
                or x.min() <= 0.012 * width
                or x.max() >= 0.99 * width
                or not 0.012 < part.mean() < 0.43
            ):
                return None
        united = parts.any(axis=0)
        if united.mean() > 0.43:
            return None
        binary.append(parts)
    for a, b in pairwise(binary):
        if np.min((a & b).sum((1, 2)) / np.maximum(1, (a | b).sum((1, 2)))) < 0.60:
            return None
    return [
        np.rint(np.clip(0.5 + 0.25 * outputs[i].max(axis=0), 0, 1) * 255).astype(np.uint8)
        for i in range(count)
    ]
