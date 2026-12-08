"""Recover reveals built band by band (pure): slanted bands lighting a black frame, and the
three columns of a frame taken over one at a time."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise
from typing import Any

import torch

from copycut_schema.preset_ops import move_layer_edges

from .build import ms


@dataclass(frozen=True, slots=True)
class WipeRun:
    end: int
    slope: float  # a band is the pixels with lo <= x - slope * y <= hi (x, y in 0-1)
    bands: tuple[tuple[int, float, float], ...]  # (first frame, lo, hi)
    flashes: tuple[
        tuple[float, ...], ...
    ] = ()  # per band: white opacity of each pale frame it arrives with


def _side_by_side(spans: list[tuple[float, float]], cfg: dict[str, Any]) -> bool:
    """Bands that fill outward in any order (v7: centre, left, right, ...): none overlaps another
    and each new one lands next to one already there."""
    for k, (lo, hi) in enumerate(spans[1:], start=1):
        earlier = spans[:k]
        if any(lo < b - cfg["wipe_touch"] and a + cfg["wipe_touch"] < hi for a, b in earlier):
            return False
        if not any(
            abs(lo - b) <= cfg["wipe_touch"] or abs(a - hi) <= cfg["wipe_touch"] for a, b in earlier
        ):
            return False
    return True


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
    """First frame after `after` that replaces most bands at once, or goes black, or by which
    sudden changes (each over `wipe_jump` of the frame) have covered the frame (v7: rows
    taking over a third at a time)."""
    jumped = torch.zeros_like(grey[0], dtype=torch.bool)
    for f in range(after + 1, len(grey)):
        changed = (grey[f].int() - grey[f - 1].int()).abs() > cfg["strip_cut_pixel"]
        replaced = sum(bool(changed[band].float().mean() >= 0.5) for band in bands)
        black = float((grey[f] > cfg["strip_luma"]).float().mean()) < cfg["wipe_min_step"]
        if changed.float().mean() >= cfg["wipe_jump"]:
            jumped |= changed
        if black or replaced >= 0.8 * len(bands) or jumped.float().mean() >= cfg["wipe_cover"]:
            return f
    return len(grey)


def _flash(
    grey: torch.Tensor, frame: int, band: torch.Tensor, cfg: dict[str, Any]
) -> tuple[float, ...]:
    """The white a band arrives in (v7: 3-4 frames at luma 235, then its footage), as opacity
    against the picture it settles on; () when it arrives with its footage."""
    level = [float(grey[f][band].float().mean()) for f in range(frame, min(len(grey), frame + 9))]
    pale = 0
    while pale < len(level) - 1 and level[pale] >= cfg["wipe_flash_luma"]:
        pale += 1
    if not 0 < pale < len(level):
        return ()
    base = level[pale]
    return tuple(round(min(1.0, (v - base) / (255 - base)), 2) for v in level[:pale])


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
        ordered = (
            all(m > 0 for m in moves) or all(m < 0 for m in moves) or _side_by_side(spans, cfg)
        )
        if abs(slope) < cfg["wipe_min_slope"] or worst < cfg["wipe_fit"] or not ordered:
            f += 1
            continue
        masks = [mask for _, mask in steps]
        flashes = tuple(_flash(grey, frame, mask, cfg) for frame, mask in steps)
        end = _end(grey, steps[-1][0] + len(flashes[-1]), masks, cfg)
        tiled = zip(steps, _tile(spans, slope), strict=True)
        bands = tuple((frame, lo, hi) for (frame, _), (lo, hi) in tiled)
        runs.append(WipeRun(end, slope, bands, flashes))
        f = end
    return runs


def apply_wipes(template: dict[str, Any], runs: list[WipeRun], fps: int) -> None:
    """Replace only video regions wholly within the measured wipe."""
    for run in runs:
        start, end = ms(run.bands[0][0], fps), ms(run.end, fps)
        layers = template["layers"]
        old = [la for la in layers if la["type"] == "video_region"
               and la["startMs"] < end and la["endMs"] > start]  # fmt: skip
        if any(la["startMs"] < start for la in old):
            continue
        for la in old:  # a clip running on past the wipe starts where it ends
            if la["endMs"] > end and "mask" not in la and "tracks" not in la:
                move_layer_edges(la, end, la["endMs"])
        removed = {la["id"] for la in old if la["startMs"] < end}
        if any(la["endMs"] > end for la in old if la["id"] in removed):
            continue
        added = []
        flashes = run.flashes or tuple(() for _ in run.bands)
        for number, ((frame, lo, hi), flash) in enumerate(zip(run.bands, flashes, strict=True), 1):
            layer_id = f"band_wipe_{run.bands[0][0]}_{number}"
            points = [[lo, 0], [hi, 0], [hi + run.slope, 1], [lo + run.slope, 1]]
            clip = {"shape": "polygon", "points": [[round(px, 3), py] for px, py in points]}
            first = ms(frame + len(flash), fps)
            if flash:
                added.append({
                    "id": f"{layer_id}_flash", "type": "shape", "zIndex": 30,
                    "startMs": ms(frame, fps), "endMs": first,
                    "geometry": {"keyframes": [{"tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1}]},
                    "clip": clip, "tracks": {"clipProgress": [{"tMs": 0, "v": 0.9999}],
                    "opacity": [{"tMs": ms(frame + k, fps) - ms(frame, fps), "v": max(0.0, v),
                                 "ease": "hold"} for k, v in enumerate(flash)]},
                    "fill": {"kind": "solid", "color": "#FFF7E8"},
                })  # fmt: skip
            added.append({
                "id": layer_id, "type": "video_region", "startMs": first, "endMs": end,
                "geometry": {"fit": "cover", "keyframes": [{
                    "tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1,
                }]},
                "clip": clip,
                # a clip at full progress is not applied at all (renderer clipAt)
                "tracks": {"clipProgress": [{"tMs": 0, "v": 0.9999}]},
                "slot": {"slotId": layer_id, "source": None, "signature": {
                    "role": "transition", "minContinuousMs": end - first,
                }},
            })  # fmt: skip
        template["layers"] = [la for la in layers if la["id"] not in removed] + added
        template["warnings"] = [w for w in template["warnings"] if w.get("layerId") not in removed]


@dataclass(frozen=True, slots=True)
class ColumnRun:
    end: int
    columns: tuple[tuple[int, int], ...]  # (first frame, which third from the left)


def detect_columns(grey: torch.Tensor, fps: int, cfg: dict[str, Any]) -> list[ColumnRun]:
    """Each third of the frame replaced once, one at a time with the other two undisturbed."""
    width = grey.shape[2]
    thirds = [slice(round(width * i / 3) + 1, round(width * (i + 1) / 3) - 1) for i in range(3)]
    changed = (grey.to(torch.int16).diff(dim=0).abs() > cfg["strip_cut_pixel"]).float()
    shares = torch.stack([changed[:, :, t].mean(dim=(1, 2)) for t in thirds], dim=1).tolist()
    gap = round(cfg["wipe_gap_seconds"] * fps)
    runs: list[ColumnRun] = []
    taken: list[tuple[int, int]] = []
    for frame, share in enumerate(shares, start=1):
        on = [i for i, s in enumerate(share) if s >= cfg["column_on"]]
        off = [i for i, s in enumerate(share) if s <= cfg["column_off"]]
        if taken and frame - taken[-1][0] > gap and len(taken) < 3:
            taken = []
        if len(taken) == 3 and len(on) >= 2:
            runs.append(ColumnRun(frame, tuple(taken)))
            taken = []
        elif len(on) == 1 and len(off) == 2:
            if on[0] in {i for _, i in taken}:
                taken = []  # a third changing again is footage moving, not a takeover
            taken.append((frame, on[0]))
        elif len(on) >= 2:
            taken = []
    return runs


def _has_column(layers: list[dict[str, Any]], starts: list[int], slack: int) -> bool:
    """A narrow layer already starts with one of the columns: another path has this reveal."""
    for la in layers:
        if la["type"] != "video_region" or all(abs(la["startMs"] - s) > slack for s in starts):
            continue
        shape = la.get("mask", la["geometry"])["keyframes"][0]
        if shape["w"] < 0.4:
            return True
    return False


def apply_columns(template: dict[str, Any], runs: list[ColumnRun], fps: int) -> None:
    """Lay each column over what is playing; the clips cut inside the run are the columns."""
    for run in runs:
        start, end = ms(run.columns[0][0], fps), ms(run.end, fps)
        layers = template["layers"]
        video = [la for la in layers if la["type"] == "video_region"]
        starts = [ms(frame, fps) for frame, _ in run.columns]
        if _has_column(layers, starts, ms(1, fps)) or any(
            la["startMs"] < start < la["endMs"] < end for la in video
        ):
            continue
        removed = {la["id"] for la in video if start <= la["startMs"] and la["endMs"] <= end}
        added = []
        for frame, third in run.columns:
            layer_id = f"column_reveal_{frame}_{third + 1}"
            added.append({
                "id": layer_id, "type": "video_region", "startMs": ms(frame, fps), "endMs": end,
                "zIndex": 2,
                "geometry": {"fit": "cover", "keyframes": [{
                    "tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1,
                }]},
                "mask": {"keyframes": [{"tMs": 0, "x": third / 3, "y": 0, "w": 1 / 3, "h": 1}]},
                "slot": {"slotId": layer_id, "source": None, "signature": {
                    "role": "transition", "minContinuousMs": end - ms(frame, fps),
                }},
            })  # fmt: skip
        template["layers"] = [la for la in layers if la["id"] not in removed] + added
        template["warnings"] = [w for w in template["warnings"] if w.get("layerId") not in removed]


def apply(template: dict[str, Any], grey: torch.Tensor, fps: int, cfg: dict[str, Any]) -> None:
    # wipes first: a column may take over a finished wipe
    apply_wipes(template, detect_wipes(grey, fps, cfg), fps)
    apply_columns(template, detect_columns(grey, fps, cfg), fps)
