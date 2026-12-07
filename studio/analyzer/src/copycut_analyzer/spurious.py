"""Boundaries the detectors emit that are not edits (pure; measured in studio/eval/THRESHOLDS.md).

A column pop is a rectangle of change, and so are a subject crossing a still shot, a wipe's
leading edge and a panel that arrives washed out before it settles: none is a panel. A cut
seen on two consecutive frames leaves a clip one frame long, which no editor placed. A burst
of motion spikes like a cut while the picture stays.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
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


def no_single_frames(
    cut_frames: list[int], pops: list[Pop], effects: Iterable[tuple[int, int]]
) -> tuple[list[int], list[Pop]]:
    """Cuts and pops without the ones that leave a clip one frame long.

    No hand-made key holds a one-frame clip (877 regions, the shortest lasts two frames). Two
    cuts on consecutive frames are one edit seen twice, and the frame between is the
    transition's own (a blend, a smear, a washed-out arrival): the clip starts on the later
    one, where the keys put it (15 of 18; the others are within the frame of tolerance). A
    pop on the frame before a cut is that cut arriving. Frames inside `effects` (start, end:
    negative windows) are left alone: effects.py settles those itself. So is a cut on a
    band's second frame: the band's start cannot move, and dropping the cut put v19's second
    clip at 8 where its key has 10 (the cut at 9 is within tolerance)."""
    held = {f for start, end in effects for f in range(start, end + 1)}
    cuts = [c for c in cut_frames if c in held or c + 1 not in cut_frames]
    return cuts, [p for p in pops if p.frame + 1 not in cuts]


def motion_not_cuts(
    cut_frames: list[int],
    change: list[float],
    alike: Callable[[int, int], float],
    cfg: dict[str, Any],
) -> list[int]:
    """The cuts without the spikes of motion and flicker. `change`: share of the band that
    changed per frame; `alike(a, b)`: correlation of frames a and b (coarse luma grid).

    A cut shows another picture and the change falls back to the shot's motion on the next
    frame. A spike that keeps the picture (`same_picture`), whose change goes on at
    `same_goes_on` of it on the next frame, with the picture still there (`same_holds`), is
    motion starting: footage that stutters (v11: every third frame moves), a whip or zoom
    setting off, a subject crossing. The next frame showing another picture is left alone: a
    flash or negative frame before a cut (v14) and a cut one frame late (v8's 253) read so.

    A flicker spikes once and settles: at most `flicker_change` of the band changes, and the
    picture is the same on the cut, the frame after it, and `flicker_reach` frames either side."""
    last = len(change) - 1
    reach = cfg["flicker_reach"]

    def motion(c: int) -> bool:
        return bool(
            change[c + 1] >= cfg["same_goes_on"] * change[c]
            and alike(c + 1, c) >= cfg["same_holds"]
        )

    def flicker(c: int) -> bool:
        return bool(
            change[c] <= cfg["flicker_change"]
            and alike(c + 1, c) >= cfg["same_holds"]
            and alike(min(last, c + reach), max(0, c - 1 - reach)) >= cfg["flicker_holds"]
        )

    return [
        c
        for c in cut_frames
        if not (
            0 < c < last and alike(c, c - 1) >= cfg["same_picture"] and (motion(c) or flicker(c))
        )
    ]
