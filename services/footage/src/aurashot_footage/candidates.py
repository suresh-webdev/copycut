"""Candidate generation for slot matching (CLAUDE.md §5.2 step 3).

Windows slide WITHIN a single continuous shot only — this is where the continuity rule is
enforced on the matching side. A window never crosses a shot boundary or spans two assets.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Shot:
    """A continuous shot inside one asset (output of shot segmentation)."""

    asset_id: str
    start_ms: int
    end_ms: int

    @property
    def length_ms(self) -> int:
        return self.end_ms - self.start_ms


@dataclass(frozen=True, slots=True)
class Window:
    asset_id: str
    in_ms: int
    out_ms: int


def candidate_windows(
    shots: list[Shot], slot_len_ms: int, step_ms: int, handle_ms: int = 0
) -> Iterator[Window]:
    """Yield every window of `slot_len_ms` inside each shot, stepping by `step_ms`.

    `handle_ms` keeps windows away from shot edges so later beat-refinement can slide the
    interval a little without crossing the boundary.
    """
    if slot_len_ms <= 0 or step_ms <= 0 or handle_ms < 0:
        raise ValueError("slot_len_ms and step_ms must be > 0, handle_ms >= 0")
    for shot in shots:
        lo = shot.start_ms + handle_ms
        hi = shot.end_ms - handle_ms - slot_len_ms
        if hi < lo:
            continue  # shot too short for this slot: never pad with another shot
        t = lo
        while t <= hi:
            yield Window(shot.asset_id, t, t + slot_len_ms)
            t += step_ms
        if (hi - lo) % step_ms:
            yield Window(shot.asset_id, hi, hi + slot_len_ms)  # flush to the shot's end
