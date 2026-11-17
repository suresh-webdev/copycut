"""Cuts and regions inside the footage band.

A full cut replaces the whole band; a region pop is a new rectangle of footage covering part of
it (the vertical strips of the Himachal intro). Both are read from how much of the band changed
between consecutive frames, measured only inside the band so layout animation is not mistaken
for a cut (CLAUDE.md §5.1 step 3).
"""

from __future__ import annotations

from dataclasses import dataclass
from statistics import median
from typing import Any

from .layout import Band


@dataclass(frozen=True, slots=True)
class Pop:
    """A region of columns [x0, x1) that started showing new footage at `frame`."""

    frame: int
    x0: int
    x1: int


def change_fraction(changed_rows: list[bytes], band: list[Band | None]) -> list[float]:
    """Share of the band that changed on each frame (0 where there is no band)."""
    out: list[float] = []
    for rows, b in zip(changed_rows, band, strict=True):
        if b is None or b[1] <= b[0]:
            out.append(0.0)
        else:
            out.append(sum(rows[b[0] : b[1]]) / 255 / (b[1] - b[0]))
    return out


def full_cuts(fraction: list[float], band: list[Band | None], cfg: dict[str, Any]) -> list[int]:
    """Frames where the whole band shows new footage.

    A cut is a spike: much of the band changes at once and far more than on the frame before.
    Fast motion keeps the share high for several frames, so it does not spike — except when a
    cut follows it, which is caught by the near-total-change rule.
    """
    out: list[int] = []
    for i in range(1, len(fraction)):
        if band[i] is None or band[i - 1] is None:
            continue  # the band appearing or disappearing is a layout event, not a cut
        now, before = fraction[i], fraction[i - 1]
        spike = now >= cfg["cut_fraction"] and now >= cfg["cut_rise"] * before
        total = now >= cfg["total_change"] and now >= cfg["total_rise"] * before
        if spike or total:
            out.append(i)
    return out


def boundaries(edge_cols: list[bytes], frames: range, edge_rows: float) -> list[int]:
    """Columns that are region boundaries over `frames`: an edge on most rows, most of the time."""
    usable = [edge_cols[f] for f in frames if f < len(edge_cols)]
    if not usable:
        return []
    width = len(usable[0])
    typical = [median(row[x] for row in usable) / 255 for x in range(width)]
    out: list[int] = []
    x = 0
    while x < width:
        if typical[x] >= edge_rows:
            run_end = x
            while run_end + 1 < width and typical[run_end + 1] >= edge_rows:
                run_end += 1
            # the gradient is strongest on the two pixels straddling the boundary
            out.append((x + run_end + 1) // 2 + 1)
            x = run_end + 1
        else:
            x += 1
    return out


def region_pops(
    changed_cols: list[bytes],
    band: list[Band | None],
    box_height: int,
    cuts: set[int],
    cfg: dict[str, Any],
) -> list[Pop]:
    """Frames where one rectangle of columns changed while the rest of the band stayed still."""
    pops: list[Pop] = []
    for i, cols in enumerate(changed_cols):
        b = band[i]
        if i == 0 or i in cuts or b is None or band[i - 1] is None:
            continue
        share = (b[1] - b[0]) / box_height
        if share < cfg["min_band_share"]:
            continue
        width = len(cols)
        level = [min(1.0, v / 255 / share) for v in cols]
        hot = [x for x in range(width) if level[x] >= cfg["column_changed"]]
        if not hot:
            continue
        x0, x1 = hot[0], hot[-1] + 1
        span = (x1 - x0) / width
        if not cfg["min_width"] <= span <= cfg["max_width"]:
            continue
        outside = [level[x] for x in range(width) if x < x0 or x >= x1]
        quiet = (sum(outside) / len(outside)) if outside else 0.0
        if len(hot) / (x1 - x0) >= 0.7 and quiet <= cfg["outside_quiet"]:
            pops.append(Pop(i, x0, x1))
    return pops


def snap(pop: Pop, lines: list[int], width: int, snap_width: float) -> Pop:
    """Move a pop's sides onto the nearest region boundary (or the frame edge)."""
    reach = snap_width * width
    options = [0, *lines, width]

    def nearest(x: int) -> int:
        best = min(options, key=lambda line: abs(line - x))
        return best if abs(best - x) <= reach else x

    return Pop(pop.frame, nearest(pop.x0), nearest(pop.x1))
