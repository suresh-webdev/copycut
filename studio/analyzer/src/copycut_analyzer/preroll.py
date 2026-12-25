"""Cut-outs shown ahead of their cut (v18, v15, v13's white silhouettes, v8).

Two or three frames before some cuts, a subject of the next shot is laid over part of the
outgoing picture. That frame changes as much as a cut does, but the viewer's cut is the frame
where the rest of the picture follows, and the keys put it there.
"""

from __future__ import annotations

from typing import Any

import torch
import torch.nn.functional as F


def _cells(frame: torch.Tensor, side: int) -> torch.Tensor:
    return F.avg_pool2d(frame[None], side)[0]


def after_preroll(
    grey: torch.Tensor, cuts: list[int], blocked: set[int], cfg: dict[str, Any]
) -> list[int]:
    """Pure: `cuts` with each cut that changes only part of the picture moved to the frame, at
    most `preroll_reach` later, where the part it left alone changes too. `grey` is a small
    proxy (frames, h, w); `blocked` frames keep their cuts."""
    side = max(1, grey.shape[2] // int(cfg["preroll_cells"]))
    still, moved = float(cfg["preroll_still"]), float(cfg["preroll_moved"])
    n = grey.shape[0]

    def change(f: int) -> torch.Tensor:
        return _cells((grey[f].float() - grey[f - 1].float()).abs(), side)

    out = set(cuts)
    for p in cuts:
        if p not in out or p in blocked or not 0 < p < n - 1:
            continue
        before, after = _cells(grey[p - 1].float(), side), _cells(grey[p].float(), side)
        live = torch.maximum(before, after) > float(cfg["preroll_background"])
        if int(live.sum()) < int(cfg["preroll_min_cells"]):
            continue
        spread = (_cells(grey[p].float() ** 2, side) - after**2).clamp(min=0).sqrt()
        m = change(p)
        # flat cells (sky, snow) read as unchanged across any cut: only textured ones count
        kept = (m < still) & live & (spread >= float(cfg["preroll_texture"]))
        part = float(((m > moved) & live).sum()) / float(live.sum())
        if float(kept.sum()) / float(live.sum()) < float(cfg["preroll_kept"]):
            continue
        if not float(cfg["preroll_part_min"]) <= part <= float(cfg["preroll_part_max"]):
            continue
        for f in range(p + 1, min(n, p + int(cfg["preroll_reach"]) + 1)):
            later = change(f) > moved
            rest = float(later[kept].float().mean())
            frame = float(later[live].float().mean())
            if rest >= float(cfg["preroll_rest"]) and frame >= float(cfg["preroll_frame"]):
                out -= set(range(p, f))
                out.add(f)
                break
    return sorted(out)
