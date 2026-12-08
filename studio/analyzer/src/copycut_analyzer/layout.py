"""Layout of a black-background Reel: where the footage band is on every frame.

The band is the run of rows that are mostly not background. Its edges are then cleaned (dark
footage makes the band look smaller than it is) and simplified into keyframes.
"""

from __future__ import annotations

import itertools
from collections import Counter
from typing import Any

Band = tuple[int, int]  # (top row, bottom row exclusive)


def bands(occupancy: list[bytes], row_fill: float) -> list[Band | None]:
    """Band per frame: first to last row whose non-background share reaches `row_fill`."""
    limit = int(row_fill * 255)
    out: list[Band | None] = []
    for rows in occupancy:
        top = next((y for y, v in enumerate(rows) if v >= limit), None)
        if top is None:
            out.append(None)
            continue
        bottom = next(y for y in range(len(rows) - 1, -1, -1) if rows[y] >= limit) + 1
        out.append((top, bottom))
    return _stable_bar_edges(out, len(occupancy[0])) if occupancy else out


def _stable_bar_edges(band: list[Band | None], height: int) -> list[Band | None]:
    """Trim brief one-sided bleed past a well-supported pair of black bars."""
    present = [b for b in band if b is not None]
    if not present:
        return band
    top = Counter(b[0] for b in present).most_common(1)[0][0]
    bottom = Counter(b[1] for b in present).most_common(1)[0][0]
    # Allow mild border jitter while establishing the dominant frame. At 720p this
    # is four rows, enough for small shifts at resampled or smeared cut edges.
    slop = max(2, round(0.006 * height))
    if top <= slop or height - bottom <= slop:
        return band
    if any(y1 <= top or y0 >= bottom for y0, y1 in present):
        return band
    steady = sum(abs(y0 - top) <= slop and abs(y1 - bottom) <= slop for y0, y1 in present)
    if steady < 0.8 * len(present):
        return band

    # A held outward edge or an opening on both sides is layout evidence. Preserve
    # the whole track so the approach and retreat from that layout stay intact.
    outsides = [
        (b is not None and b[0] < top - slop, b is not None and b[1] > bottom + slop) for b in band
    ]
    if any(up and down for up, down in outsides):
        return band
    if not any(up or down for up, down in outsides):
        return band
    for side in (0, 1):
        runs = itertools.groupby(outside[side] for outside in outsides)
        if any(on and sum(1 for _ in run) >= 3 for on, run in runs):
            return band
    return [(max(top, b[0]), min(bottom, b[1])) if b is not None else None for b in band]


def episodes(band: list[Band | None], min_frames: int) -> list[tuple[int, int]]:
    """Frame ranges [start, end) during which a band is on screen."""
    out: list[tuple[int, int]] = []
    start: int | None = None
    for i, b in enumerate([*band, None]):
        if b is not None and start is None:
            start = i
        elif b is None and start is not None:
            if i - start >= min_frames:
                out.append((start, i))
            start = None
    return out


def fix_dark_footage(
    band: list[Band | None], segments: list[tuple[int, int]], tolerance: int,
    still_px: int, still_tolerance: int,
) -> list[Band | None]:  # fmt: skip
    """Undo band shrinkage caused by dark footage.

    Dark pixels read as background, so a dark clip makes the band look smaller for exactly the
    frames of that clip. The error is one-sided (the band can only look smaller), and it starts
    and ends on the clip's cuts. So for each clip (`segments`, [start, end) between cuts), an
    edge that sits inside the straight line joining its neighbours' edges is replaced by that
    line, over the whole clip or over a run of it that touches one of its cuts. Real layout
    moves are not aligned to a single clip, so they are left alone.
    """
    fixed = list(band)

    def edge(frame: int, side: int) -> int | None:
        b = fixed[frame] if 0 <= frame < len(fixed) else None
        return b[side] if b is not None else None

    for start, end in segments:
        for side, inward in ((0, 1), (1, -1)):  # top grows when shrunk, bottom gets smaller
            before, after = edge(start - 1, side), edge(end, side)
            if before is None and after is None:
                continue
            a = before if before is not None else after
            z = after if after is not None else before
            if a is None or z is None:
                continue
            span = end - start + 1
            trend = [a + (z - a) * (f - start + 1) / span for f in range(start, end)]
            actual = [edge(f, side) for f in range(start, end)]
            if any(v is None for v in actual):
                continue
            # The tolerance keeps slow layout moves that the neighbours' trend does not quite
            # follow. When the edge is in the same place (within `still_px`) on both sides of
            # the clip, the layout is not moving and cannot have moved for this one clip only:
            # a smaller shrink (beyond `still_tolerance`), e.g. a few dark rows at the edge of
            # the footage, is footage too.
            still = before is not None and after is not None and abs(before - after) <= still_px
            limit = still_tolerance if still else tolerance
            shrunk = [
                (v - t) * inward > limit
                for v, t in zip(actual, trend, strict=True)
                if v is not None
            ]
            inside = [f for f, s in zip(range(start, end), shrunk, strict=True) if s]
            if not inside:
                continue
            whole = len(inside) == end - start
            # Dark footage can also cover only part of a clip (a dark foreground entering or
            # leaving the shot). Then the shrunk frames are one run that starts or ends on a
            # cut with footage on both sides of the clip, and the edge is on the trend
            # elsewhere. A real layout move (e.g. the band closing at the end of an episode)
            # does not snap back to the trend on a cut.
            run = inside == list(range(inside[0], inside[-1] + 1))
            on_cut = inside[0] == start or inside[-1] == end - 1
            partial = run and on_cut and before is not None and after is not None
            if whole or partial:
                for f in inside:
                    current = fixed[f]
                    if current is not None:
                        value = round(trend[f - start])
                        fixed[f] = (value, current[1]) if side == 0 else (current[0], value)
    return fixed


def simplify(points: list[tuple[int, float]], tolerance: float) -> list[tuple[int, float]]:
    """Ramer-Douglas-Peucker on (frame, value): fewest points within `tolerance` of the data."""
    if len(points) <= 2:
        return points
    (f0, v0), (f1, v1) = points[0], points[-1]
    worst, index = 0.0, 0
    for i in range(1, len(points) - 1):
        f, v = points[i]
        expected = v0 + (v1 - v0) * (f - f0) / (f1 - f0)
        if abs(v - expected) > worst:
            worst, index = abs(v - expected), i
    if worst <= tolerance:
        return [points[0], points[-1]]
    left = simplify(points[: index + 1], tolerance)
    return left[:-1] + simplify(points[index:], tolerance)


def band_keyframes(
    band: list[Band | None], start: int, end: int, tolerance: float
) -> list[tuple[int, int, int]]:
    """(frame, top, bottom) keyframes describing the band over frames [start, end)."""
    present = [(f, band[f]) for f in range(start, end) if band[f] is not None]
    tops = simplify([(f, float(b[0])) for f, b in present if b], tolerance)
    bottoms = simplify([(f, float(b[1])) for f, b in present if b], tolerance)
    frames = sorted({f for f, _ in tops} | {f for f, _ in bottoms})

    def at(points: list[tuple[int, float]], frame: int) -> int:
        for (fa, va), (fb, vb) in itertools.pairwise(points):
            if fa <= frame <= fb:
                return round(va + (vb - va) * (frame - fa) / (fb - fa))
        return round(points[-1][1] if frame > points[-1][0] else points[0][1])

    return [(f, at(tops, f), at(bottoms, f)) for f in frames]


def inset_columns(
    occupancy: list[bytes], band: list[Band | None], box_height: int, frames: range,
    row_fill: float, min_margin: float, max_lit: float,
) -> tuple[int, int] | None:  # fmt: skip
    """Pure: (x0, x1) of footage narrower than the frame over `frames` (a photo framed on the
    background), from each column's median fill. A column's fill is relative to that frame's
    band height (a thin band at the top of a tall box still fills its columns). None when the
    footage spans the width, the margins are under `min_margin` of it, or they are not the dark
    background: more than `max_lit` of either lit on the median frame (dark footage at the sides
    of a full-frame clip leaves its columns unfilled too)."""
    usable = []
    for f in frames:
        b = band[f] if f < len(band) else None
        if f < len(occupancy) and b is not None:
            share = (b[1] - b[0]) / box_height
            usable.append([min(255.0, v / share) for v in occupancy[f]])
    if not usable:
        return None
    width = len(usable[0])
    limit = row_fill * 255
    filled = [sorted(row[x] for row in usable)[len(usable) // 2] >= limit for x in range(width)]
    if True not in filled:
        return None
    x0, x1 = filled.index(True), width - filled[::-1].index(True)
    if x0 < min_margin * width or width - x1 < min_margin * width:
        return None
    # two columns of slack at the picture's own edges
    for side in (slice(0, max(1, x0 - 2)), slice(min(width - 1, x1 + 2), width)):
        lit = sorted(sum(row[side]) / len(row[side]) for row in usable)
        if lit[len(lit) // 2] > max_lit * 255:
            return None
    return x0, x1


def narrow_insets(
    template: dict[str, Any], occupancy: list[bytes], band: list[Band | None],
    box_size: tuple[int, int], fps: int, cfg: dict[str, Any],
) -> None:  # fmt: skip
    """Base clips whose footage is narrower than the frame (a photo framed on the dark
    background, v3 at 12 s) get that width in their box and mask (in place). `occupancy`:
    the footage box's occupancy columns per frame; `box_size`: its (width, height) in px."""
    box_w, box_h = box_size
    for la in template["layers"]:
        if la["type"] != "video_region" or la.get("zIndex", 0) != 0 or "cutout" in la:
            continue
        frames = range(round(la["startMs"] * fps / 1000), round(la["endMs"] * fps / 1000))
        cols = inset_columns(
            occupancy, band, box_h, frames, cfg["row_fill"], cfg["inset_margin"], cfg["inset_lit"]
        )
        if cols is None:
            continue
        x, w = round(cols[0] / box_w, 4), round((cols[1] - cols[0]) / box_w, 4)
        for k in [*la["geometry"]["keyframes"], *(la.get("mask") or {}).get("keyframes", [])]:
            k["x"], k["w"] = x, w


def drop_lopsided_masks(template: dict[str, Any], off_centre: float) -> None:
    """Bars closing over a full-frame clip come in from both sides. A mask shrinking from one
    side only is dark footage (a night sky, a dark roof) read as the background."""
    for layer in template["layers"]:
        box = layer.get("geometry", {}).get("keyframes", [{}])[0]
        if "mask" not in layer or box.get("w", 0) < 0.99 or box.get("h", 0) < 0.99:
            continue
        shrunk = [k for k in layer["mask"]["keyframes"] if k["h"] < 0.98]
        even = sum(abs(2 * k["y"] + k["h"] - 1) <= off_centre for k in shrunk)
        if even < len(shrunk) / 2:
            del layer["mask"]
