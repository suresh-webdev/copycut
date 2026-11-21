"""Score a candidate window of footage against one slot (CLAUDE.md §5.2 step 4).

Terms (ADR 0004 order): what the slot's edits need and what the reference showed (fit.py, from
the clip's descriptions), similarity to the reference frames (content.py), camera motion and
technical quality, and the slot's pace (an editor's placement: calm, sharp showcase shots in the
held slots, movement in the montage flashes, the action peak on a beat in between). Each is
0-1; the total is the weighted mean of the terms a window has.
Colour is deliberately not scored: the reference's colour is its grade, and the footage is
graded after matching (grade.py). Pose is not scored yet.
"""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Sequence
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
    shake: float | None = None


def window_stats(frames: list[FrameFeat], in_ms: int, out_ms: int) -> WindowStats | None:
    """Mean features of the analysed frames inside [in_ms, out_ms), or the nearest frame.

    `frames` must be sorted by time. Windows shorter than the sampling interval may contain no
    frame at all; then the closest frame stands in for them.
    """
    if not frames:
        return None
    lo = bisect_left(frames, in_ms, key=lambda f: f.t_ms)
    hi = bisect_left(frames, out_ms, key=lambda f: f.t_ms)
    inside = frames[lo:hi]
    if not inside:
        mid = (in_ms + out_ms) // 2
        i = min(bisect_left(frames, mid, key=lambda f: f.t_ms), len(frames) - 1)
        nearest = min((frames[max(i - 1, 0)], frames[i]), key=lambda f: abs(f.t_ms - mid))
        inside = [nearest]
    # the first frame's motion value compares it with footage before the window: skip it
    motion = [_subject(f) for f in inside[1:]] or [_subject(inside[0])]
    shake = [f.shake for f in inside if f.shake is not None]
    return WindowStats(
        luma=fmean(f.luma for f in inside),
        sat=fmean(f.sat for f in inside),
        warmth=fmean(f.warmth for f in inside),
        blur=fmean(f.blur for f in inside),
        motion=fmean(motion),
        motion_spread=pstdev(motion) if len(motion) > 1 else 0.0,
        shake=(fmean(v * v for v in shake) ** 0.5 if shake else None),
    )


def context_stats(
    frames: list[FrameFeat], in_ms: int, out_ms: int, context_ms: int
) -> WindowStats | None:
    """[window_stats] over at least `context_ms` centred on the window: shake and blur need
    several analysed frames, and a 133 ms flash holds one at most."""
    pad = max(0, (context_ms - (out_ms - in_ms)) // 2)
    return window_stats(frames, max(0, in_ms - pad), out_ms + pad)


def _ramp(value: float, zero_at: float, one_at: float) -> float:
    """Linear 0-1 ramp between two anchor values (works in either direction)."""
    if zero_at == one_at:
        return 1.0 if value >= one_at else 0.0
    return min(1.0, max(0.0, (value - zero_at) / (one_at - zero_at)))


def motion_score(motion: dict[str, Any] | None, s: WindowStats, cfg: MatchConfig) -> float:
    kind = (motion or {}).get("type")
    if s.shake is not None:
        return 1.0 - _ramp(s.shake, 0.0, cfg.shake_max * 2)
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
    steady = (
        1.0 - _ramp(s.motion_spread, cfg.slow_max, cfg.medium_max)
        if s.shake is None
        else 1.0 - _ramp(s.shake, cfg.shake_max, cfg.shake_max * 2)
    )
    return sharp, exposed, steady


def quality_score(s: WindowStats, cfg: MatchConfig) -> float:
    sharp, exposed, steady = quality_parts(s, cfg)
    return 0.5 * sharp + 0.25 * exposed + 0.25 * steady


def passes_gate(s: WindowStats, cfg: MatchConfig) -> bool:
    """The quality gate (ADR 0004): EVERY part must be acceptable. A mean would let a blurred
    but well-exposed window through."""
    return min(quality_parts(s, cfg)) >= cfg.min_quality


def slot_pace(length_ms: int, cfg: MatchConfig) -> str:
    """'hold' (a showcase shot), 'beat' or 'flash' (montage), from the slot's length alone."""
    if length_ms >= cfg.hold_ms:
        return "hold"
    return "beat" if length_ms >= cfg.flash_ms else "flash"


def energy_scale(frames: dict[str, list[FrameFeat]]) -> list[float]:
    """Every analysed frame's motion in this footage, sorted (each clip's first frame has no
    previous frame to compare with and is left out): what [energy] ranks against."""
    return sorted(_subject(f) for fr in frames.values() for f in fr[1:])


def _subject(frame: FrameFeat) -> float:
    return frame.motion if frame.subject_motion is None else frame.subject_motion


def energy(scale: list[float], motion: float) -> float:
    """0-1: how busy a window is compared with the rest of THIS footage (0 calmest)."""
    return bisect_left(scale, motion) / len(scale) if scale else 0.5


def pace_fit(
    pace: str, energy_: float, sharp: float, steady: float, target: float | None = None
) -> float | None:
    """How well a window suits its slot's pace: a hold shows off a calm, sharp, steady shot (a
    held shot shows every shake); a flash wants movement (a still landscape for 4 frames reads
    as nothing). Beat shots are judged by [beat_fit] instead, so None."""
    if target is not None:
        timing = 1 - abs(energy_ - target)
        return (timing + sharp + steady) / 3.0 if pace == "hold" else timing
    if pace == "hold":
        return ((1.0 - energy_) + sharp + steady) / 3.0
    if pace == "flash":
        return energy_
    return None


def beat_fit(
    frames: list[FrameFeat],
    in_ms: int,
    out_ms: int,
    slot_start_ms: int,
    beats_ms: Sequence[int],
    cfg: MatchConfig,
) -> float | None:
    """0-1: the window's clearest action moment (its motion peak) lands on a beat inside the
    slot. None when the slot holds no beat or the window has too few analysed frames."""
    slot_end = slot_start_ms + out_ms - in_ms
    inside = [b for b in beats_ms if slot_start_ms <= b < slot_end]
    lo = bisect_left(frames, in_ms, key=lambda f: f.t_ms)
    hi = bisect_left(frames, out_ms, key=lambda f: f.t_ms)
    window = frames[lo + 1 : hi]
    if not inside or len(window) < 3:
        return None
    peak = max(window, key=_subject)
    prominence = _ramp(_subject(peak) - fmean(map(_subject, window)), 0.0, cfg.peak_prominence)
    at = slot_start_ms + peak.t_ms - in_ms  # the footage plays straight, so this is Reel time
    off = min(abs(at - b) for b in inside)
    return prominence * (1.0 - _ramp(off, cfg.peak_near_ms, cfg.peak_far_ms))


def activity_at(frames: list[FrameFeat], time: int, scale: list[float]) -> float:
    i = bisect_left(frames, time, key=lambda f: f.t_ms)
    before = frames[max(0, i - 1)]
    after = frames[min(len(frames) - 1, i)]
    sample = before if time - before.t_ms <= after.t_ms - time else after
    return energy(scale, _subject(sample))


def score_window(
    signature: dict[str, Any],
    s: WindowStats,
    cfg: MatchConfig,
    similarity: float | None = None,
    needs: float | None = None,
    subject: float | None = None,
    role: float | None = None,
    pace: float | None = None,
    beat: float | None = None,
    size: float | None = None,
    interest: float | None = None,
    framing: float | None = None,
) -> float:
    """0-1 fit of a window to a slot (higher is better): the weighted mean of the terms it has.
    `needs` and `subject` (fit.py, from descriptions) and `similarity` (content.py) are None
    when there is nothing to judge them by; they are then left out, not guessed."""
    # A strong visual match across the reference samples should influence selection
    # even when broad labels like “people” fit many unrelated scenes.
    reference_weight = cfg.weight_similarity
    if similarity is not None:
        reference_weight += similarity * cfg.weight_subject
        if needs is None and subject is None and interest is not None:
            # With no usable descriptions, the reference supplies the subject evidence.
            reference_weight += cfg.weight_interest
    terms = [
        (cfg.weight_motion, motion_score(signature.get("motion"), s, cfg)),
        (cfg.weight_quality, quality_score(s, cfg)),
        (reference_weight, similarity),
        (cfg.weight_needs, needs),
        (cfg.weight_subject, subject),
        (cfg.weight_role, role),
        (cfg.weight_pace, pace),
        (cfg.weight_beat, beat),
        (cfg.weight_size, size),
        (cfg.weight_interest, interest),
        (cfg.weight_framing, framing),
    ]
    have = [(w, v) for w, v in terms if v is not None]
    return sum(w * v for w, v in have) / sum(w for w, _ in have)
