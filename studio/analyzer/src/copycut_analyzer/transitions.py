"""Soft transitions at a boundary (CLAUDE.md §5.1 step 4): fade or dip to black vs hard cut.

Frames are small luma grids of the footage box. Around a detected boundary every window of
frames [s, e) is tried as the transition, with A = the frame before it and B = the frame after:

- fade:          F_t ~ w_t * A + (1 - w_t) * B, w falling from 1 to 0 across the window;
- dip to black:  F_t ~ g_t * A (going dark), then g_t * B (coming back), g reaching near 0;
- hard cut:      every in-between frame already looks like A or like B (motion only).

A soft transition is reported only when its residual is a small share of the hard-cut residual
AND the in-between frames are clearly unlike both A and B. Otherwise it is a cut: a false soft
transition changes the edit, a missed one is only reported as a cut (as before).

All sums use a Gram matrix of the frames around the boundary, so each window costs O(frames).
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class Soft:
    kind: str  # "fade" | "dip_to_black"
    start: int  # first in-between frame
    end: int  # first frame that is fully the incoming clip
    ratio: float  # model residual / hard-cut residual (smaller = clearer)


def warm_flash_end(
    colours: list[tuple[int, int, int]], start: int, resume: int, fps: int, cfg: dict[str, Any]
) -> int | None:
    """Find a short warm brightness pulse near a dark gap that returns to normal footage."""
    limit = round(cfg["warm_flash_max_ms"] * fps / 1000)
    stop = min(start + limit, len(colours) - 1)
    if start == 0 or not start < resume < stop:
        return None
    if colours[start - 1][0] > cfg["warm_flash_dark_luma"]:
        return None

    def warm(frame: int) -> bool:
        _, u, v = colours[frame]
        return v - u >= int(cfg["warm_flash_chroma"])

    hits = [frame for frame in range(start, stop) if warm(frame)]
    if len(hits) < cfg["warm_flash_min_frames"]:
        return None
    end = hits[-1] + 1
    if end <= resume or end + 1 > stop or warm(end + 1):
        return None
    peak = max(colours[frame][0] for frame in hits)
    return end if peak - colours[end + 1][0] >= cfg["warm_flash_luma_jump"] else None


def _gram(frames: list[list[float]]) -> list[list[float]]:
    n = len(frames)
    g = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i, n):
            g[i][j] = g[j][i] = sum(a * b for a, b in zip(frames[i], frames[j], strict=True))
    return g


def soft_transition(
    grids: list[list[float]], boundary: int, first: int, last: int, cfg: dict[str, Any]
) -> Soft | None:
    """Best soft transition around `boundary` (the frame the detector marked as the cut).

    The outgoing clip's frames start at `first` and the incoming clip's end at `last`
    (exclusive): a transition never reaches past the neighbouring boundaries.
    """
    reach = cfg["max_side_frames"]
    lo, hi = max(first, boundary - reach - 1), min(last - 1, len(grids) - 1, boundary + reach)
    if hi - lo < 3:
        return None
    window = grids[lo : hi + 1]
    g = _gram(window)
    cells = len(window[0])

    def dist(i: int, j: int) -> float:  # squared distance between frames lo+i and lo+j
        return g[i][i] - 2 * g[i][j] + g[j][j]

    best: Soft | None = None

    def better(kind: str, s: int, e: int, ratio: float) -> Soft:
        """Keep the LONGEST window that fits: a shorter piece of a real fade fits as well,
        while a window reaching into pure A or B frames breaks the weight constraints."""
        candidate = Soft(kind, s, e, round(ratio, 4))
        if best is None or (e - s, -ratio) > (best.end - best.start, -best.ratio):
            return candidate
        return best

    for s, e in itertools.product(range(lo + 1, boundary + 1), range(boundary + 1, hi + 1)):
        if e - s < cfg["min_frames"]:
            continue
        a, b = s - 1 - lo, e - lo
        between = range(s - lo, e - lo)
        ab = dist(a, b)
        if ab <= 0:
            continue
        cut = sum(min(dist(t, a), dist(t, b)) for t in between)
        # the in-between frames must be clearly unlike both ends, or there is nothing to fit
        if cut < cfg["min_mismatch"] ** 2 * cells * len(between):
            continue
        # fade: w_t = <F-B, A-B> / |A-B|^2, residual = |F-B|^2 - w_t^2 |A-B|^2
        alphas = [(g[t][a] - g[t][b] - g[a][b] + g[b][b]) / ab for t in between]
        fade_res = sum(dist(t, b) - al * al * ab for t, al in zip(between, alphas, strict=True))
        smooth = all(x > y for x, y in itertools.pairwise(alphas))
        if smooth and all(cfg["alpha_min"] <= al <= cfg["alpha_max"] for al in alphas):
            ratio = max(0.0, fade_res) / cut
            if ratio <= cfg["max_residual_ratio"]:
                best = better("fade", s, e, ratio)
        # dip: each frame is A or B scaled towards black; the darkest one is near black
        gains, dip_res = [], 0.0
        for t in between:
            ga = g[t][a] / g[a][a] if g[a][a] else 0.0
            gb = g[t][b] / g[b][b] if g[b][b] else 0.0
            ra, rb = g[t][t] - ga * g[t][a], g[t][t] - gb * g[t][b]
            dip_res += min(ra, rb)
            gains.append(ga if ra <= rb else -gb)  # negative marks "B coming back"
        darkest = min(abs(x) for x in gains)
        # going dark on A then brightening on B: A-gains fall, then B-gains rise
        order = all(
            (x >= 0 and (y < 0 or y < x)) or (x < 0 and y < 0 and -y > -x)
            for x, y in itertools.pairwise(gains)
        )
        if order and darkest <= cfg["dip_dark_gain"]:
            ratio = max(0.0, dip_res) / cut
            if ratio <= cfg["max_residual_ratio"]:
                best = better("dip_to_black", s, e, ratio)
    return best
