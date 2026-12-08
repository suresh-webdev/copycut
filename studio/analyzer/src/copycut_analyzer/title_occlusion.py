"""Verify that a moving foreground accounts for missing fill in a fixed display title."""

from __future__ import annotations

from dataclasses import dataclass

import torch
import torch.nn.functional as F

MISSING_INK_RANGE = (0.05, 0.65)


@dataclass(frozen=True, slots=True)
class TitleInk:
    """The stationary glyph pixels and their visibility on each frame of a crop."""

    colour: tuple[int, int, int]
    glyph: torch.Tensor
    visible: torch.Tensor
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class TitleSeed:
    """Verified title with its span in reference frames and its OCR box in canvas pixels."""

    layer_id: str
    start: int
    end: int
    box: tuple[int, int, int, int]
    colour: tuple[int, int, int]


def measure_ink(frames: torch.Tensor, seed_frame: int) -> TitleInk | None:
    """Recover a wide title's fixed solid-colour glyphs from a roughly positioned OCR box."""
    if not 0 <= seed_frame < len(frames) or min(frames.shape[1:3]) < 3:
        return None
    rgb = frames.to(torch.int16)
    sample = rgb[seed_frame].view(-1, 3)
    bins = sample // 8
    code = bins[:, 0].long() * 1024 + bins[:, 1].long() * 32 + bins[:, 2].long()
    chromatic = (sample.amax(1) - sample.amin(1)) >= 56
    histogram = torch.bincount(code[chromatic], minlength=32**3)
    most_common = histogram.argmax()
    cluster = sample[chromatic & (code == most_common)]
    if len(cluster) < 0.12 * len(sample):
        return None
    colour = cluster.median(0).values
    near = visible_ink(rgb, colour)
    seed = near[seed_frame]
    if not bool(seed.any()):
        return None
    present = near[:, seed].float().mean(1) >= 0.35
    start, end = seed_frame, seed_frame + 1
    while start > 0 and bool(present[start - 1]):
        start -= 1
    while end < len(present) and bool(present[end]):
        end += 1
    if end - start < 3:
        return None
    glyph = glyph_core(near[start:end])
    if not bool(glyph.any()):
        return None
    r, g, b = (int(value) for value in colour)
    return TitleInk((r, g, b), glyph, near, start, end)


def visible_ink(rgb: torch.Tensor, colour: torch.Tensor) -> torch.Tensor:
    return (rgb.to(torch.int16) - colour).abs().amax(-1) <= 16


def glyph_core(visible: torch.Tensor) -> torch.Tensor:
    glyph = visible.float().mean(0) >= 0.2
    # Skip antialiased edges, where fill may change with background or compression.
    return -F.max_pool2d(-glyph.float()[None, None], 3, 1, 1)[0, 0] > 0


@dataclass(frozen=True, slots=True)
class Occlusion:
    """Coverage fractions explaining how fixed title fill disappeared on one frame."""

    missing: float
    explained: float
    foreground: float
    background: float

    def confirmed(self) -> bool:
        return (
            MISSING_INK_RANGE[0] <= self.missing <= MISSING_INK_RANGE[1]
            and self.explained >= 0.60
            and self.foreground >= 0.70
            and self.background >= 0.75
        )


def _share(mask: torch.Tensor, within: torch.Tensor) -> float:
    count = int(within.sum())
    return float((mask & within).sum()) / count if count else 0.0


def evidence(glyph: torch.Tensor, visible: torch.Tensor, matte: torch.Tensor) -> Occlusion:
    """A person-shaped matte should remove ink only where it overlaps the expected glyph."""
    missing = glyph & ~visible
    return Occlusion(
        missing=_share(missing, glyph),
        explained=_share(matte, missing),
        foreground=_share(missing, matte & glyph),
        background=_share(visible, ~matte & glyph),
    )


def ink_colour(crop: torch.Tensor, share: float) -> tuple[int, ...]:
    """Pure: the text's fill in an (h, w, 3) crop of its box: the median of the `share` of
    the pixels farthest from the colour around the box's edge. The brightest third took the
    sky behind test3's red title; a thin font fills less than a third of its box (v16)."""
    c = crop.float()
    ring = torch.cat([c[:2].reshape(-1, 3), c[-2:].reshape(-1, 3),
                      c[:, :2].reshape(-1, 3), c[:, -2:].reshape(-1, 3)])  # fmt: skip
    far = (c - ring.median(dim=0).values).abs().sum(-1)
    ink = c[far >= far.flatten().quantile(1 - share)]
    return tuple(int(v) for v in ink.median(dim=0).values.tolist())


def ink_mask(
    crop: torch.Tensor, fill: tuple[int, ...], distance: float, close: int
) -> torch.Tensor:
    """Pure: black letters on white from the pixels near the fill colour, small holes (stars,
    texture) closed: Florence reads a textured title from this when it misses it in the frame."""
    near = (crop.float() - torch.tensor(fill, dtype=torch.float32)).abs().sum(-1) <= distance
    m = near.float()[None, None]
    k = close | 1
    m = -F.max_pool2d(-F.max_pool2d(m, k, 1, k // 2), k, 1, k // 2)
    black = torch.where(m[0, 0] > 0, 0, 255).to(torch.uint8)
    return black[..., None].expand(-1, -1, 3).contiguous()


def mask_iou(a: torch.Tensor, b: torch.Tensor) -> float:
    """Pure: intersection over union of the black letters of two `ink_mask` images."""
    x, y = a[..., 0] == 0, b[..., 0] == 0
    union = int((x | y).sum())
    return int((x & y).sum()) / union if union else 0.0
