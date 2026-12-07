"""Recover slanted parallel bands revealed one at a time from a black frame (pure)."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise
from typing import Any

import torch

from .build import ms


@dataclass(frozen=True, slots=True)
class WipeRun:
    end: int
    slope: float  # a band is the pixels with lo <= x - slope * y <= hi (x, y in 0-1)
    bands: tuple[tuple[int, float, float], ...]  # (first frame, lo, hi)


def _solid(mask: torch.Tensor) -> torch.Tensor:
    """The pixels whose neighbourhood is mostly set: specks and thin lettering are no band."""
    near = torch.nn.functional.avg_pool2d(mask.float()[None, None], 5, 1, 2)[0, 0]
    return mask & (near >= 0.6)


def _steps(lit: torch.Tensor, start: int, gap: int, cfg: dict[str, Any]) -> list[Any]:
    """(frame, newly lit pixels) for each sudden growth of the lit area, while nothing goes out."""
    covered = lit[start]
    steps = [(start, _solid(covered))]
    for f in range(start + 1, len(lit)):
        if f - steps[-1][0] > gap or (lit[f] & covered).sum() < cfg["wipe_keep"] * covered.sum():
            break
        new = _solid(lit[f] & ~covered)
        if new.float().mean() >= cfg["wipe_min_step"]:
            steps.append((f, new))
        covered = covered | lit[f]
    return steps


def _fit(masks: list[torch.Tensor]) -> tuple[float, float, list[tuple[float, float]]]:
    """The shared slope whose bands overlap the newly lit areas best, and the worst overlap."""
    height, width = masks[0].shape
    y = ((torch.arange(height) + 0.5) / height).view(-1, 1)
    x = ((torch.arange(width) + 0.5) / width).view(1, -1)
    best: tuple[float, float, float, list[tuple[float, float]]] = (-1.0, 0.0, 0.0, [])
    for slope in (step / 50 for step in range(-150, 151)):
        u = x - slope * y
        spans, overlaps = [], []
        for mask in masks:
            inside = u[mask]
            lo, hi = (float(v) for v in torch.quantile(inside, torch.tensor([0.01, 0.99])))
            band = (u >= lo) & (u <= hi)
            overlaps.append(float((band & mask).sum() / (band | mask).sum()))
            spans.append((lo, hi))
        mean = sum(overlaps) / len(overlaps)
        if mean > best[0]:
            best = (mean, slope, min(overlaps), spans)
    return best[1], best[2], best[3]


def _tile(spans: list[tuple[float, float]], slope: float) -> list[tuple[float, float]]:
    """Neighbouring bands share an edge and an outer band reaches the frame's corner: measured
    edges stop short of both, which would leave black slivers."""
    low, high = min(0.0, -slope), max(1.0, 1.0 - slope)  # the range of x - slope * y
    order = sorted(range(len(spans)), key=lambda i: spans[i][0])
    out = list(spans)
    for a, b in pairwise(order):
        edge = (out[a][1] + spans[b][0]) / 2
        out[a], out[b] = (out[a][0], edge), (edge, spans[b][1])
    first, last = order[0], order[-1]
    if out[first][0] - low < 0.1:
        out[first] = (low, out[first][1])
    if high - out[last][1] < 0.1:
        out[last] = (out[last][0], high)
    return out


def _end(grey: torch.Tensor, after: int, bands: list[torch.Tensor], cfg: dict[str, Any]) -> int:
    """First frame after `after` that replaces most bands at once, or goes black."""
    for f in range(after + 1, len(grey)):
        changed = (grey[f].int() - grey[f - 1].int()).abs() > cfg["strip_cut_pixel"]
        replaced = sum(bool(changed[band].float().mean() >= 0.5) for band in bands)
        black = float((grey[f] > cfg["strip_luma"]).float().mean()) < cfg["wipe_min_step"]
        if black or replaced >= 0.8 * len(bands):
            return f
    return len(grey)


def detect_wipes(grey: torch.Tensor, fps: int, cfg: dict[str, Any]) -> list[WipeRun]:
    """`grey`: (frames, h, w) luma proxy. Rows and columns are not slanted: other paths own them."""
    lit = grey > cfg["strip_luma"]
    share = lit.float().mean(dim=(1, 2)).tolist()
    gap = round(cfg["wipe_gap_seconds"] * fps)
    runs: list[WipeRun] = []
    f = 0
    while f < len(grey):
        if not cfg["wipe_min_step"] <= share[f] <= cfg["wipe_max_first"]:
            f += 1
            continue
        steps = _steps(lit, f, gap, cfg)
        if len(steps) < cfg["wipe_min_bands"]:
            f += 1
            continue
        slope, worst, spans = _fit([mask for _, mask in steps])
        middles = [(lo + hi) / 2 for lo, hi in spans]
        moves = [b - a for a, b in pairwise(middles)]
        ordered = all(m > 0 for m in moves) or all(m < 0 for m in moves)
        if abs(slope) < cfg["wipe_min_slope"] or worst < cfg["wipe_fit"] or not ordered:
            f += 1
            continue
        end = _end(grey, steps[-1][0], [mask for _, mask in steps], cfg)
        tiled = zip(steps, _tile(spans, slope), strict=True)
        bands = tuple((frame, lo, hi) for (frame, _), (lo, hi) in tiled)
        runs.append(WipeRun(end, slope, bands))
        f = end
    return runs


def apply_wipes(template: dict[str, Any], runs: list[WipeRun], fps: int) -> None:
    """Replace only video regions wholly within the measured wipe."""
    for run in runs:
        start, end = ms(run.bands[0][0], fps), ms(run.end, fps)
        layers = template["layers"]
        old = [la for la in layers if la["type"] == "video_region"
               and la["startMs"] < end and la["endMs"] > start]  # fmt: skip
        if any(la["startMs"] < start or la["endMs"] > end for la in old):
            continue
        removed = {la["id"] for la in old}
        added = []
        for number, (frame, lo, hi) in enumerate(run.bands, start=1):
            layer_id = f"band_wipe_{run.bands[0][0]}_{number}"
            points = [[lo, 0], [hi, 0], [hi + run.slope, 1], [lo + run.slope, 1]]
            added.append({
                "id": layer_id, "type": "video_region", "startMs": ms(frame, fps), "endMs": end,
                "geometry": {"fit": "cover", "keyframes": [{
                    "tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1,
                }]},
                "clip": {"shape": "polygon",
                         "points": [[round(px, 3), py] for px, py in points]},
                # a clip at full progress is not applied at all (renderer clipAt)
                "tracks": {"clipProgress": [{"tMs": 0, "v": 0.9999}]},
                "slot": {"slotId": layer_id, "source": None, "signature": {
                    "role": "transition", "minContinuousMs": end - ms(frame, fps),
                }},
            })  # fmt: skip
        template["layers"] = [la for la in layers if la["id"] not in removed] + added
        template["warnings"] = [w for w in template["warnings"] if w.get("layerId") not in removed]
