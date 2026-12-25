"""Footage profiles (ADR 0004): what matching needs from one clip, computed ONCE from one decode
and reused by every later match (another template, a re-match after an edit).

Stored as `<store>/<sha256 of the file>/profile.json` plus `embeddings.f32` (raw little-endian
float32): no pickle, nothing executable on load. Keyed by the file's content, so a renamed copy is
reused and an edited file is not; `params` records the analysis settings, and a profile made with
other settings is recomputed.

Derived user data (root CLAUDE.md §10): no file names inside, never logged, and deleted by
`prune` once unused for `[profile] retention_days`. Faces: nothing identifying is stored.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import struct
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import torch

from .content import FrameEmbs
from .describe import Box, Description
from .features import FrameFeat

VERSION = 6  # bump when what a profile holds, or how it is computed, changes
_FIELDS = ("t_ms", "luma", "sat", "warmth", "blur", "motion", "scene")
_CAMERA_FIELDS = ("cam_dx", "cam_dy", "shake", "subject_motion")


@dataclass(frozen=True, slots=True)
class Profile:
    frames: list[FrameFeat]  # the proxy analysis at `[sampling] fps`
    scenes: list[FrameFeat]  # a scene score for every frame (cuts need full frame rate)
    embeddings: FrameEmbs | None  # SigLIP 2 at `embed_fps`; None when the weights are absent
    descriptions: list[Description] | None = None  # Florence-2 at `[describe] fps`; ditto
    colour: list[tuple[int, list[float]]] | None = None  # (t_ms, colour.colour_sums) per frame


def digest(path: Path) -> str:
    """sha256 of the file's bytes (far cheaper than decoding it)."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def _rows(frames: list[FrameFeat], *, camera: bool = False) -> list[list[float | None]]:
    fields = (*_FIELDS, *_CAMERA_FIELDS) if camera else _FIELDS
    return [[getattr(f, k) for k in fields] for f in frames]


def _feats(rows: list[list[Any]]) -> list[FrameFeat]:
    frames = []
    for row in rows:
        if len(row) == len(_FIELDS):
            frames.append(FrameFeat(int(row[0]), *map(float, row[1:])))
        elif len(row) == len(_FIELDS) + len(_CAMERA_FIELDS):
            time_ms, luma, saturation, warmth, blur, motion, scene, dx, dy = map(float, row[:9])
            shake = None if row[9] is None else float(row[9])
            subject = None if row[10] is None else float(row[10])
            if (
                not all(math.isfinite(v) for v in (dx, dy, shake or 0.0, subject or 0.0))
                or abs(dx) > 0.51
                or abs(dy) > 0.51
                or (shake or 0.0) < 0
            ):
                raise ValueError("invalid camera sample")
            frames.append(
                FrameFeat(
                    int(time_ms),
                    luma,
                    saturation,
                    warmth,
                    blur,
                    motion,
                    scene,
                    dx,
                    dy,
                    shake,
                    subject,
                )
            )
        else:
            raise ValueError("invalid feature row")
    return frames


def save(store: Path, key: str, profile: Profile, params: dict[str, Any]) -> None:
    """Write atomically: a crash mid-write never leaves a half profile that loads."""
    final = store / key
    tmp = store / f".{key}.{os.getpid()}.tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    embs = profile.embeddings
    doc = {
        "params": params,
        "frames": _rows(profile.frames, camera=True),
        "scenes": _rows(profile.scenes),
        "descriptions": None if profile.descriptions is None else [
            {"t": d.t_ms, "caption": d.caption,
             "boxes": [[b.label, b.x0, b.y0, b.x1, b.y1] for b in d.boxes]}
            for d in profile.descriptions
        ],
        "colour": None if profile.colour is None else {
            "times": [t for t, _ in profile.colour],
            "dim": len(profile.colour[0][1]) if profile.colour else 0,
        },
        "embeddings": None if embs is None else {
            "times": [t for t, _ in embs], "dim": int(embs[0][1].numel()) if embs else 0,
        },
    }  # fmt: skip
    (tmp / "profile.json").write_text(json.dumps(doc), encoding="utf-8")
    if profile.colour:
        rows = [v for _, sums in profile.colour for v in sums]
        (tmp / "colour.f32").write_bytes(struct.pack(f"<{len(rows)}f", *rows))
    if embs:
        flat = torch.stack([v for _, v in embs]).float().flatten().tolist()
        (tmp / "embeddings.f32").write_bytes(struct.pack(f"<{len(flat)}f", *flat))
    shutil.rmtree(final, ignore_errors=True)
    tmp.rename(final)


def load(
    store: Path, key: str, params: dict[str, Any] | None, *, allow_previous: bool = False
) -> Profile | None:
    """The stored profile, or None if missing, made with other settings or unreadable. With
    `params` None any settings of this VERSION do (a reader of one part, such as grading).
    Loading counts as a use for the retention window."""
    folder = store / key
    try:
        doc = json.loads((folder / "profile.json").read_text("utf-8"))
        versions = (VERSION - 1, VERSION) if allow_previous else (VERSION,)
        actual = doc["params"]
        if (actual != params) if params is not None else (actual["version"] not in versions):
            return None
        embeddings: FrameEmbs | None = None
        if doc["embeddings"] is not None:
            times, dim = doc["embeddings"]["times"], doc["embeddings"]["dim"]
            raw = (folder / "embeddings.f32").read_bytes() if times else b""
            if len(raw) != 4 * dim * len(times):
                return None
            vecs = torch.tensor(struct.unpack(f"<{dim * len(times)}f", raw)).view(len(times), dim)
            embeddings = [(int(t), vecs[i]) for i, t in enumerate(times)]
        descriptions = None if doc["descriptions"] is None else [
            Description(int(d["t"]), str(d["caption"]),
                        [Box(str(b[0]), *map(float, b[1:])) for b in d["boxes"]])
            for d in doc["descriptions"]
        ]  # fmt: skip
        colour = None
        if doc["colour"] is not None:
            times, dim = doc["colour"]["times"], doc["colour"]["dim"]
            raw = (folder / "colour.f32").read_bytes() if times else b""
            if len(raw) != 4 * dim * len(times):
                return None
            vals = struct.unpack(f"<{dim * len(times)}f", raw)
            colour = [(int(t), list(vals[i * dim : (i + 1) * dim])) for i, t in enumerate(times)]
        profile = Profile(
            _feats(doc["frames"]), _feats(doc["scenes"]), embeddings, descriptions, colour
        )
    except (OSError, ValueError, KeyError, TypeError, struct.error):
        return None
    folder.touch()
    return profile


def get_or_build(
    store: Path, key: str, params: dict[str, Any], build: Callable[[], Profile]
) -> tuple[Profile, bool]:
    """(profile, reused): the stored one, else `build()` it once and store it."""
    found = load(store, key, params)
    if found is not None:
        return found, True
    made = build()
    save(store, key, made, params)
    return made, False


def prune(store: Path, retention_days: float, now: float | None = None) -> int:
    """Delete profiles unused for `retention_days`, and leftovers of interrupted writes as old."""
    if not store.is_dir():
        return 0
    cutoff = (time.time() if now is None else now) - retention_days * 86400
    gone = 0
    for folder in store.iterdir():
        if folder.is_dir() and folder.stat().st_mtime < cutoff:
            shutil.rmtree(folder)
            gone += 1
    return gone
