"""Confirm and track foreground people over a verified chromatic display title."""

from __future__ import annotations

import gc
import itertools
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import torch

from .cutout_layout import Region
from .cutout_mattes import Sam2Video, keyframes_to_run
from .florence_text import Florence, model_dir
from .title_occlusion import MISSING_INK_RANGE, TitleSeed, evidence, glyph_core, visible_ink


@dataclass(slots=True)
class TitleForeground:
    start: int
    end: int
    slot_id: str
    title_id: str
    mattes: list[torch.Tensor]


@dataclass(slots=True)
class Prompt:
    start: int
    end: int
    slot_id: str
    seed: int
    boxes: list[list[int]]


def _prompts(
    frames: torch.Tensor, first: int, regions: list[Region], width: int, reader: Florence,
) -> list[Prompt]:  # fmt: skip
    end = first + len(frames)
    # The current implementation tracks independent, full-footage source slots. A panel's own
    # matte coordinates and z-order need extra evidence before inserting one into a collage.
    overlapping = sorted(
        (r for r in regions if r.start < end and first < r.end), key=lambda r: r.start
    )
    if any(r.x0 != 0 or r.x1 != width or r.is_panel() or r.shaped for r in overlapping) or any(
        a.end > b.start for a, b in itertools.pairwise(overlapping)
    ):
        return []
    prompts = []
    for r in overlapping:
        start, stop = max(first, r.start), min(end, r.end)
        if stop - start < 3 or any(f in r.closed for f in range(start, stop)):
            continue
        seed = (start + stop) // 2
        boxes = reader.people(frames[seed - first])
        if boxes:
            prompts.append(Prompt(start, stop, r.slot_id, seed, boxes))
    return prompts


def detect(
    frames: torch.Tensor, title: TitleSeed, crop: tuple[int, int, int, int],
    regions: list[Region], proxy_width: int, models: dict[str, Any], cfg: dict[str, Any],
) -> tuple[list[TitleForeground], int]:  # fmt: skip
    """Only emit a tied foreground when its SAM matte explains the missing title ink."""
    if len(frames) < 3:
        return [], 0
    h, w = frames.shape[1:3]
    crop_x, crop_y, crop_w, crop_h = crop
    x0, y0, x1, y1 = title.box
    left, right = (max(0, min(w, round((x - crop_x) * w / crop_w))) for x in (x0, x1))
    top, bottom = (max(0, min(h, round((y - crop_y) * h / crop_h))) for y in (y0, y1))
    if right - left < 3 or bottom - top < 3:
        return [], 0
    rgb = frames[:, top:bottom, left:right]
    visible = visible_ink(rgb, torch.tensor(title.colour, dtype=torch.int16))
    glyph = glyph_core(visible)
    if not bool(glyph.any()):
        return [], 0
    missing = (~visible[:, glyph]).float().mean(1)
    lo, hi = MISSING_INK_RANGE
    if int(((missing >= lo) & (missing <= hi)).sum()) < 2:
        return [], 0
    reader = Florence(model_dir(models))
    prompts = _prompts(frames, title.start, regions, proxy_width, reader)
    del reader
    gc.collect()
    if torch.backends.mps.is_available():
        torch.mps.empty_cache()
    if not prompts:
        return [], 0
    sam = Sam2Video(Path(cfg["model_dir"]))
    tracked = 0
    found = []
    for p in prompts:
        start, end = p.start - title.start, p.end - title.start
        duration = frames[start:end]
        measured = visible[start:end]
        seed = p.seed - p.start
        influence = torch.zeros((h, w), dtype=torch.bool)
        for x0, y0, x1, y1 in p.boxes:
            influence[y0:y1, x0:x1] = True
        checks = keyframes_to_run(duration, influence, seed, cfg)
        predicted = sam.track_boxes([duration[i] for i in checks], checks.index(seed), p.boxes)
        tracked += len(checks)
        confirmed = sum(
            evidence(glyph, measured[i], matte[top:bottom, left:right]).confirmed()
            for i, matte in zip(checks, predicted, strict=True)
        )
        if confirmed < max(2, math.ceil(len(checks) * 0.60)):
            continue
        masks, k = [], 0
        for i in range(len(duration)):
            while k + 1 < len(checks) and checks[k + 1] <= i:
                k += 1
            masks.append(predicted[k])
        found.append(TitleForeground(p.start, p.end, p.slot_id, title.layer_id, masks))
    return found, tracked
