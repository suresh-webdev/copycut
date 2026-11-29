"""Boundaries the detectors emit that are not edits (pure; measured in studio/eval/THRESHOLDS.md).

A column pop is a rectangle of change, and so are a subject crossing a still shot, a wipe's
leading edge and a panel that arrives washed out before it settles: none is a panel.
"""

from __future__ import annotations

from typing import Any

from .cuts import Pop

FRACTIONS = (0.0, 1 / 4, 1 / 3, 1 / 2, 2 / 3, 3 / 4, 1.0)  # where split screens put their seams


def _shot(frame: int, cut_frames: list[int]) -> int:
    return max((c for c in cut_frames if c <= frame), default=0)


def layout_panels(
    pops: list[Pop], cut_frames: list[int], width: int, cfg: dict[str, Any]
) -> list[Pop]:
    """The pops that are panels of a layout.

    Washed-out arrival: a panel may flash in and settle up to `settle_frames` later, which pops
    the same columns twice (`same_columns`, overlap over union); the panel starts on the last.

    Layout: a panel's sides sit on the frame's edge, a half, third or quarter of the width
    (`layout_snap`), or the pops of its shot tile the frame from edge to edge with gaps under
    `tile_gap` (strips of any width; dark footage at a strip's side leaves a gap); a pop at
    least `wide` across is a clip with margins. Anything else is a rectangle of motion.
    Restoring the cut the detector had on such a frame was tried: it split v21's 404-536 at a
    subject swap (2 key cuts gained on v18, 1 key region lost)."""
    hard = [c for c in cut_frames if c not in {p.frame for p in pops}]
    shots = [_shot(p.frame, hard) for p in pops]

    def same(a: Pop, b: Pop) -> bool:
        union = max(a.x1, b.x1) - min(a.x0, b.x0)
        return bool(min(a.x1, b.x1) - max(a.x0, b.x0) >= cfg["same_columns"] * union)

    washed = {
        i
        for i, p in enumerate(pops)
        for j, q in enumerate(pops)
        if shots[i] == shots[j] and 0 < q.frame - p.frame <= cfg["settle_frames"] and same(p, q)
    }
    live = [i for i in range(len(pops)) if i not in washed]
    reach = cfg["layout_snap"] * width

    def placed(x: int) -> bool:
        return bool(min(abs(x - f * width) for f in FRACTIONS) <= reach)

    def tiled(shot: int) -> bool:
        edge: int | None = None
        for i in sorted(live, key=lambda i: pops[i].x0):
            if shots[i] != shot:
                continue
            if pops[i].x0 > (reach if edge is None else edge + cfg["tile_gap"] * width):
                return False
            edge = max(edge or 0, pops[i].x1)
        return edge is not None and edge >= width - reach

    return [
        pops[i]
        for i in live
        if pops[i].x1 - pops[i].x0 >= cfg["wide"] * width
        or (placed(pops[i].x0) and placed(pops[i].x1))
        or tiled(shots[i])
    ]
