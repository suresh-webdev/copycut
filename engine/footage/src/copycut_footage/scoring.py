"""Score a candidate window of footage against one slot (CLAUDE.md §5.2 step 4).

Terms (ADR 0004 order): what the slot's edits need and what the reference showed (fit.py, from
the clip's descriptions), similarity to the reference frames (content.py), camera motion and
technical quality. Each is 0-1; the total is the weighted mean of the terms a window has.
Colour is deliberately not scored: the reference's colour is its grade, and the footage is
graded after matching (grade.py). Pose is not scored yet.
"""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass
from statistics import fmean, pstdev
from typing import Any

from .config import MatchConfig
from .features import FrameFeat


@dataclass(frozen=True, slots=True)
class WindowStats:
    luma: float
    sat: float
    warmth: float
    blur: float
    motion: float
    motion_spread: float  # how uneven the motion is: high = shaky or erratic


def window_stats(frames: list[FrameFeat], in_ms: int, out_ms: int) -> WindowStats | None:
    """Mean features of the analysed frames inside [in_ms, out_ms), or the nearest frame.

    `frames` must be sorted by time. Windows shorter than the sampling interval may contain no
    frame at all; then the closest frame stands in for them.
    """
    if not frames:
        return None
    times = [f.t_ms for f in frames]
    lo, hi = bisect_left(times, in_ms), bisect_left(times, out_ms)
    inside = frames[lo:hi]
    if not inside:
        mid = (in_ms + out_ms) // 2
        i = min(bisect_left(times, mid), len(frames) - 1)
        nearest = min((frames[max(i - 1, 0)], frames[i]), key=lambda f: abs(f.t_ms - mid))
        inside = [nearest]
    # the first frame's motion value compares it with footage before the window: skip it
    motion = [f.motion for f in inside[1:]] or [inside[0].motion]
    return WindowStats(
        luma=fmean(f.luma for f in inside),
        sat=fmean(f.sat for f in inside),
        warmth=fmean(f.warmth for f in inside),
        blur=fmean(f.blur for f in inside),
        motion=fmean(motion),
        motion_spread=pstdev(motion) if len(motion) > 1 else 0.0,
    )


def _ramp(value: float, zero_at: float, one_at: float) -> float:
    """Linear 0-1 ramp between two anchor values (works in either direction)."""
    if zero_at == one_at:
        return 1.0 if value >= one_at else 0.0
    return min(1.0, max(0.0, (value - zero_at) / (one_at - zero_at)))


def motion_score(motion: dict[str, Any] | None, s: WindowStats, cfg: MatchConfig) -> float:
    kind = (motion or {}).get("type")
    if kind is None:
        return 0.5
    if kind == "static":
        return 1.0 - _ramp(s.motion, cfg.still_max, cfg.slow_max)
    lo, hi = {
        "slow": (cfg.still_max, cfg.slow_max),
        "medium": (cfg.slow_max, cfg.medium_max),
        "fast": (cfg.medium_max, 2 * cfg.medium_max),
    }.get((motion or {}).get("speed", "medium"), (cfg.slow_max, cfg.medium_max))
    if s.motion < lo:
        return _ramp(s.motion, 0.0, lo) * 0.8  # too still for a moving shot
    if s.motion > hi:
        return 1.0 - _ramp(s.motion, hi, 2 * hi)
    return 1.0


def quality_parts(s: WindowStats, cfg: MatchConfig) -> tuple[float, float, float]:
    """(sharp, exposed, steady), each 0-1."""
    sharp = 1.0 - _ramp(s.blur, cfg.blur_good, cfg.blur_bad)
    exposed = min(
        _ramp(s.luma, cfg.under_exposed / 2, cfg.under_exposed),
        1.0 - _ramp(s.luma, cfg.over_exposed, 255.0),
    )
    steady = 1.0 - _ramp(s.motion_spread, cfg.slow_max, cfg.medium_max)
    return sharp, exposed, steady


def quality_score(s: WindowStats, cfg: MatchConfig) -> float:
    sharp, exposed, steady = quality_parts(s, cfg)
    return 0.5 * sharp + 0.25 * exposed + 0.25 * steady


def passes_gate(s: WindowStats, cfg: MatchConfig) -> bool:
    """The quality gate (ADR 0004): EVERY part must be acceptable. A mean would let a blurred
    but well-exposed window through."""
    return min(quality_parts(s, cfg)) >= cfg.min_quality


def score_window(
    signature: dict[str, Any],
    s: WindowStats,
    cfg: MatchConfig,
    similarity: float | None = None,
    needs: float | None = None,
    subject: float | None = None,
    role: float | None = None,
) -> float:
    """0-1 fit of a window to a slot (higher is better): the weighted mean of the terms it has.
    `needs` and `subject` (fit.py, from descriptions) and `similarity` (content.py) are None
    when there is nothing to judge them by; they are then left out, not guessed."""
    terms = [
        (cfg.weight_motion, motion_score(signature.get("motion"), s, cfg)),
        (cfg.weight_quality, quality_score(s, cfg)),
        (cfg.weight_similarity, similarity),
        (cfg.weight_needs, needs),
        (cfg.weight_subject, subject),
        (cfg.weight_role, role),
    ]
    have = [(w, v) for w, v in terms if v is not None]
    return sum(w * v for w, v in have) / sum(w for w, _ in have)
