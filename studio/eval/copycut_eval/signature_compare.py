"""Slot signatures of an automatic template vs the hand-made key (called by template_compare).

Clips are paired by start frame (±1, cut-out layers excluded, as for cut recall). Per pair:
`shotType`, `subject`, `colorMood`, `motion.type`, and `motion.dir` where the key gives one.
The key's labels are one person's judgement (its provenance gives them confidence 0.6), and
several montage clips are only a sliver of footage in the key too.

Embedding sanity (refFrames vectors in `embeddings.npz` next to the template):
- self retrieval: each slot's mid-frame embedding finds its own slot first among every slot's
  start+end embedding;
- start/end closer: a slot's start frame is closer to its own end frame than to any other
  slot's end frame.
Neither proves the embeddings match footage well; they catch crops from the wrong place or
time, and mixed-up keys.
"""

from __future__ import annotations

import ast
import math
import struct
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

Vector = list[float]


@dataclass(frozen=True, slots=True)
class SignatureScore:
    slots_matched: int
    shot_type_accuracy: float
    subject_accuracy: float
    color_mood_accuracy: float
    motion_type_accuracy: float
    motion_dirs_true: int  # key clips that give a camera direction
    motion_dir_accuracy: float
    embedding_slots: int
    embedding_self_retrieval: float
    embedding_start_end_closer: float


def _frame(ms: int, fps: int) -> int:
    return int((2 * ms * fps + 1000) // 2000)


def _clips(template: dict[str, Any]) -> list[dict[str, Any]]:
    return [la for la in template["layers"] if la["type"] == "video_region" and "cutout" not in la]


def pair_clips(
    key: dict[str, Any], auto: dict[str, Any]
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """(key clip, auto clip) pairs whose starts are within ±1 frame."""
    fps = key["meta"]["fps"]
    by_frame = {_frame(a["startMs"], fps): a for a in _clips(auto)}
    pairs = []
    for k in _clips(key):
        f = _frame(k["startMs"], fps)
        match = next((by_frame[g] for g in (f, f - 1, f + 1) if g in by_frame), None)
        if match is not None:
            pairs.append((k, match))
    return pairs


def read_npz(path: Path) -> dict[str, Vector]:
    """1-D float32 arrays of an .npz, read with the standard library (no array package)."""
    out: dict[str, Vector] = {}
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            data = z.read(name)
            head_len = struct.unpack("<H", data[8:10])[0]
            header = ast.literal_eval(data[10 : 10 + head_len].decode("latin1"))
            if header["descr"] != "<f4" or len(header["shape"]) != 1:
                raise ValueError("embeddings must be 1-D little-endian float32")
            n = int(header["shape"][0])
            out[name.removesuffix(".npy")] = list(
                struct.unpack(f"<{n}f", data[10 + head_len : 10 + head_len + 4 * n])
            )
    return out


def _cos(a: Vector, b: Vector) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return dot / max(1e-12, math.sqrt(sum(x * x for x in a) * sum(y * y for y in b)))


def embedding_sanity(vectors: dict[str, Vector], slot_ids: list[str]) -> tuple[int, float, float]:
    """(slots with start/mid/end vectors, self retrieval, start/end closer)."""
    ids = [s for s in slot_ids if all(f"{s}_{p}" in vectors for p in ("start", "mid", "end"))]
    if len(ids) < 2:
        return len(ids), 0.0, 0.0
    gallery = {s: [a + b for a, b in zip(vectors[f"{s}_start"], vectors[f"{s}_end"], strict=True)]
               for s in ids}  # fmt: skip
    retrieved = closer = 0
    for s in ids:
        mid, start = vectors[f"{s}_mid"], vectors[f"{s}_start"]
        retrieved += max(ids, key=lambda t: _cos(mid, gallery[t])) == s
        own = _cos(start, vectors[f"{s}_end"])
        closer += all(own > _cos(start, vectors[f"{t}_end"]) for t in ids if t != s)
    return len(ids), round(retrieved / len(ids), 4), round(closer / len(ids), 4)


def score_signatures(
    key: dict[str, Any], auto: dict[str, Any], vectors: dict[str, Vector]
) -> SignatureScore:
    pairs = pair_clips(key, auto)
    sig = [(k["slot"]["signature"], a["slot"]["signature"]) for k, a in pairs]
    n = max(1, len(sig))

    def share(field: str) -> float:
        return round(sum(bool(k.get(field) == a.get(field)) for k, a in sig) / n, 4)

    motion = [(k.get("motion", {}), a.get("motion", {})) for k, a in sig]
    dirs = [(k, a) for k, a in motion if "dir" in k]
    embedded, retrieval, closer = embedding_sanity(vectors, [a["slot"]["slotId"] for _, a in pairs])
    return SignatureScore(
        slots_matched=len(sig),
        shot_type_accuracy=share("shotType"),
        subject_accuracy=share("subject"),
        color_mood_accuracy=share("colorMood"),
        motion_type_accuracy=round(sum(k.get("type") == a.get("type") for k, a in motion) / n, 4),
        motion_dirs_true=len(dirs),
        motion_dir_accuracy=(
            round(sum(k["dir"] == a.get("dir") for k, a in dirs) / len(dirs), 4) if dirs else 1.0
        ),
        embedding_slots=embedded,
        embedding_self_retrieval=retrieval,
        embedding_start_end_closer=closer,
    )


def signature_failures(score: SignatureScore, t: dict[str, float]) -> list[str]:
    """Metrics below their threshold (empty = pass)."""
    checks = [
        ("shotType accuracy", score.shot_type_accuracy, "shot_type_accuracy_min"),
        ("subject accuracy", score.subject_accuracy, "subject_accuracy_min"),
        ("colorMood accuracy", score.color_mood_accuracy, "color_mood_accuracy_min"),
        ("motion type accuracy", score.motion_type_accuracy, "motion_type_accuracy_min"),
        ("motion dir accuracy", score.motion_dir_accuracy, "motion_dir_accuracy_min"),
        ("embedding self retrieval", score.embedding_self_retrieval,
         "embedding_self_retrieval_min"),
        ("embedding start/end closer", score.embedding_start_end_closer,
         "embedding_start_end_closer_min"),
    ]  # fmt: skip
    return [f"{name} {value} < {t[limit]}" for name, value, limit in checks if value < t[limit]]
