"""Colour statistics measured once per clip (ADR 0004): per-frame additive sums stored in the
clip's profile; any interval's `ClipStats` is the sum of its frames' sums, so grading never
decodes the footage again. Numbers only, no thumbnails of user footage."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

import torch

if TYPE_CHECKING:
    from .grade import GradeConfig

RGB = tuple[float, float, float]


@dataclass(frozen=True, slots=True)
class ClipStats:
    black: float  # 2nd percentile of luma
    mid: float  # median luma
    white: float  # 98th percentile of luma
    sat: float  # mean HSV saturation
    warmth: float  # mean R - B of the brightest 10 % of pixels: the colour of the light
    neutral: RGB | None  # mean colour of near-neutral pixels; None when too few to trust
    green: float  # share of pixels that are clearly green (foliage, grass)
    blue: float  # share of pixels that are clearly blue (sky, sea)


LUMA_BINS = 256
_HEAD = 8  # pixels, saturation sum, neutral count, neutral r g b sums, green count, blue count
SUMS_LEN = _HEAD + 2 * LUMA_BINS  # then a luma histogram, then the sum of R - B per luma bin


def colour_sums(rgb: torch.Tensor, cfg: GradeConfig) -> list[float]:
    """One frame (h, w, 3 uint8) → additive colour sums. Adding the sums of an interval's frames
    and calling `stats_from_sums` gives `measure` of those pixels (to a 1/256 luma bin), so a
    clip's profile grades any interval without decoding it again (ADR 0004)."""
    p = rgb.reshape(-1, 3).double() / 255
    r, g, b = p.unbind(1)
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    hi, lo = p.max(1).values, p.min(1).values
    sat = torch.where(hi > 0, (hi - lo) / hi.clamp_min(1e-12), torch.zeros_like(hi))
    neutral = (
        (sat <= cfg.neutral_max_sat) & (y >= cfg.neutral_min_luma) & (y <= cfg.neutral_max_luma)
    )
    d = (hi - lo).clamp_min(1e-12)
    rc, gc, bc = (hi - r) / d, (hi - g) / d, (hi - b) / d
    h6 = torch.where(r == hi, bc - gc, torch.where(g == hi, 2 + rc - bc, 4 + gc - rc))
    hue = torch.remainder(h6 / 6, 1.0) * 360  # colorsys.rgb_to_hsv's hue
    hued = sat >= cfg.hue_min_sat
    green = hued & (hue >= cfg.green_hue[0]) & (hue <= cfg.green_hue[1])
    blue = hued & (hue >= cfg.blue_hue[0]) & (hue <= cfg.blue_hue[1])
    k = (y * LUMA_BINS).long().clamp(0, LUMA_BINS - 1)
    hist = torch.bincount(k, minlength=LUMA_BINS).double()
    rb = torch.bincount(k, weights=r - b, minlength=LUMA_BINS)
    m = p[neutral]
    head = [float(p.shape[0]), float(sat.sum()), float(m.shape[0]),
            *(m.sum(0).tolist() if m.shape[0] else [0.0, 0.0, 0.0]),
            float(green.sum()), float(blue.sum())]  # fmt: skip
    return head + hist.tolist() + rb.tolist()


def stats_from_sums(rows: Sequence[Sequence[float]], cfg: GradeConfig) -> ClipStats:
    """Pure: the summed colour sums of an interval's frames → its ClipStats (see `measure`)."""
    if not rows:
        raise ValueError("no frames to measure")
    t = [sum(col) for col in zip(*rows, strict=True)]
    n = t[0]
    if n <= 0:
        raise ValueError("no pixels to measure")
    hist, rb = t[_HEAD : _HEAD + LUMA_BINS], t[_HEAD + LUMA_BINS :]

    def pct(q: float) -> float:
        rank, seen = min(n - 1, int(q * n)), 0.0  # `_pct` on the sorted lumas
        for k, count in enumerate(hist):
            seen += count
            if seen > rank:
                return (k + 0.5) / LUMA_BINS
        return 1.0

    top_n = n - int(0.9 * n)  # the brightest 10 %, as `measure`
    need, warm = top_n, 0.0
    for k in range(LUMA_BINS - 1, -1, -1):
        if need <= 0:
            break
        take = min(need, hist[k])
        warm += rb[k] * take / hist[k] if hist[k] else 0.0
        need -= take
    neutral_n = t[2]
    mean_neutral: RGB | None = None
    if neutral_n and neutral_n >= cfg.min_neutral_share * n:
        mean_neutral = (t[3] / neutral_n, t[4] / neutral_n, t[5] / neutral_n)
    return ClipStats(
        black=pct(0.02), mid=pct(0.5), white=pct(0.98), sat=t[1] / n, warmth=warm / top_n,
        neutral=mean_neutral, green=t[6] / n, blue=t[7] / n,
    )  # fmt: skip
