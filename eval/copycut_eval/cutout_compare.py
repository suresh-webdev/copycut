"""Cut-out layers of an automatic template vs the hand-made key (called by template_compare).

Layers are paired one-to-one by time overlap (largest overlap first). Per pair: start/end error
in frames, the `continues` link (same clip: the linked slots start within ±1 frame), the white
silhouette effect, and the subject label (diagnostic: the analyzer cannot classify subjects).

Mask quality: the analyzer's SAM 2.1 matte video against the difference-key alpha that
`reference_plates` builds from the KEY (the same alpha `make recreate` uses), over the key's
cut-out frame ranges. The difference key is itself an estimate (it also keys background drift
on moving plates), so this IoU is bounded well below 1 by the answer key.
"""

from __future__ import annotations

import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from copycut_eval import reference_plates as plates

IOU_WIDTH = 180  # both mattes are compared at this width (area-scaled, then halved at 50%)
TIMEOUT_S = 600


@dataclass(frozen=True, slots=True)
class CutoutScore:
    cutouts_true: int
    cutouts_found: int
    cutout_recall: float  # share of key cut-outs paired with an auto cut-out (time overlap)
    cutout_precision: float  # share of auto cut-outs paired with a key cut-out
    cutout_start_error: int  # worst |start| difference over pairs, frames
    cutout_end_error: int  # worst |end| difference over pairs, frames
    continues_accuracy: float  # pairs whose `continues` link agrees (both none, or same clip)
    silhouette_accuracy: float  # pairs that agree on the silhouette_white effect
    cutout_subject_accuracy: float  # pairs with the same cutout.subject (diagnostic only)


def _frame(ms: int, fps: int) -> int:
    return (2 * ms * fps + 1000) // 2000


def _span(layer: dict[str, Any], fps: int) -> tuple[int, int]:
    return _frame(layer["startMs"], fps), _frame(layer["endMs"], fps)


def _cutouts(template: dict[str, Any]) -> list[dict[str, Any]]:
    return [la for la in template["layers"] if la["type"] == "video_region" and "cutout" in la]


def match_cutouts(
    key: list[dict[str, Any]], auto: list[dict[str, Any]], fps: int
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """One-to-one (key, auto) pairs that overlap in time, largest overlap first."""
    options = []
    for i, k in enumerate(key):
        for j, a in enumerate(auto):
            (ks, ke), (as_, ae) = _span(k, fps), _span(a, fps)
            overlap = min(ke, ae) - max(ks, as_)
            if overlap > 0:
                options.append((-overlap, i, j))
    used_k: set[int] = set()
    used_a: set[int] = set()
    pairs = []
    for _, i, j in sorted(options):
        if i not in used_k and j not in used_a:
            used_k.add(i)
            used_a.add(j)
            pairs.append((key[i], auto[j]))
    return pairs


def _linked_start(template: dict[str, Any], layer: dict[str, Any], fps: int) -> int | None:
    slot = layer["cutout"].get("continues")
    target = next(
        (la for la in template["layers"] if la.get("slot", {}).get("slotId") == slot), None
    )
    return None if slot is None or target is None else _frame(target["startMs"], fps)


def _white(layer: dict[str, Any]) -> bool:
    return any(e["type"] == "silhouette_white" for e in layer.get("effects", [])) or any(
        u["name"] == "silhouette_white" for u in layer.get("presets", [])
    )  # 1.0 effect or 1.1 preset (ADR 0003)


def score_cutouts(key: dict[str, Any], auto: dict[str, Any]) -> CutoutScore:
    fps = key["meta"]["fps"]
    truth, found = _cutouts(key), _cutouts(auto)
    pairs = match_cutouts(truth, found, fps)
    links = []
    for k, a in pairs:
        ks, as_ = _linked_start(key, k, fps), _linked_start(auto, a, fps)
        links.append(ks == as_ if ks is None or as_ is None else abs(ks - as_) <= 1)
    n = len(pairs)
    starts = [abs(_span(k, fps)[0] - _span(a, fps)[0]) for k, a in pairs]
    ends = [abs(_span(k, fps)[1] - _span(a, fps)[1]) for k, a in pairs]
    white = [_white(k) == _white(a) for k, a in pairs]
    subject = [k["cutout"]["subject"] == a["cutout"]["subject"] for k, a in pairs]
    return CutoutScore(
        cutouts_true=len(truth),
        cutouts_found=len(found),
        cutout_recall=round(n / len(truth), 4) if truth else 1.0,
        cutout_precision=round(n / len(found), 4) if found else 1.0,
        cutout_start_error=max(starts, default=0),
        cutout_end_error=max(ends, default=0),
        continues_accuracy=round(sum(links) / n, 4) if n else 0.0,
        silhouette_accuracy=round(sum(white) / n, 4) if n else 0.0,
        cutout_subject_accuracy=round(sum(subject) / n, 4) if n else 0.0,
    )


def cutout_failures(score: CutoutScore, iou: float | None, t: dict[str, float]) -> list[str]:
    out = []
    checks = [
        ("cut-out recall", score.cutout_recall, t["cutout_recall_min"], False),
        ("cut-out precision", score.cutout_precision, t["cutout_precision_min"], False),
        ("cut-out start error", score.cutout_start_error, t["cutout_start_error_max"], True),
        ("cut-out end error", score.cutout_end_error, t["cutout_end_error_max"], True),
        ("continues accuracy", score.continues_accuracy, t["continues_accuracy_min"], False),
        ("silhouette accuracy", score.silhouette_accuracy, t["silhouette_accuracy_min"], False),
    ]
    if iou is not None:
        checks.append(("cut-out mask IoU", iou, t["cutout_mask_iou_min"], False))
    for name, value, limit, is_max in checks:
        if (value > limit) if is_max else (value < limit):
            out.append(f"{name} {value} {'>' if is_max else '<'} {limit}")
    return out


# --- mask IoU ---------------------------------------------------------------------------------


def mask_iou(pred: list[bytes], truth: list[bytes], level: int = 128) -> float:
    """Mean per-frame IoU of two lists of grey frames (pixel >= level is subject). A frame
    where both are empty counts as 1."""
    scores = []
    for p, t in zip(pred, truth, strict=True):
        inter = union = 0
        for a, b in zip(p, t, strict=True):
            pa, tb = a >= level, b >= level
            inter += pa and tb
            union += pa or tb
        scores.append(inter / union if union else 1.0)
    return round(sum(scores) / len(scores), 4) if scores else 0.0


def _grey_frames(cmd_input: list[str], vf: str, frames: list[int], w: int, h: int) -> list[bytes]:
    pick = "+".join(f"eq(n\\,{f})" for f in frames)
    cmd = ["ffmpeg", "-nostdin", "-v", "error", *cmd_input,
           "-vf", f"{vf}select='{pick}',scale={w}:{h}:flags=area,format=gray",
           "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "gray", "-"]  # fmt: skip
    raw = subprocess.run(cmd, capture_output=True, check=True, timeout=TIMEOUT_S).stdout
    return [raw[i * w * h : (i + 1) * w * h] for i in range(len(frames))]


def key_frames(key: dict[str, Any]) -> list[int]:
    """Frames where the key shows a cut-out (its merged cut-out episodes)."""
    return [f for s, e in plates.cutout_episodes(key, key["meta"]["fps"]) for f in range(s, e)]


def matte_iou(key: dict[str, Any], reference: Path, matte: Path) -> float:
    """SAM matte vs the key's difference-key alpha over the key's cut-out frames."""
    from copycut_eval import reconstruction  # local import: heavy runner only needed here

    ref = reconstruction.probe_reference(reference)
    h = round(IOU_WIDTH * ref.height / ref.width)
    frames = key_frames(key)
    with tempfile.TemporaryDirectory() as tmp:
        public = Path(tmp) / "public"
        public.mkdir()
        reconstruction.split_reference(key, reference, ref, public)
        alpha = public / reconstruction.CUTOUTS_NAME
        truth = _grey_frames(
            ["-c:v", "libvpx-vp9", "-i", str(alpha)], "alphaextract,", frames, IOU_WIDTH, h
        )
    pred = _grey_frames(["-i", str(matte)], "", frames, IOU_WIDTH, h)
    return mask_iou(pred, truth)
