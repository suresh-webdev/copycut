"""Frame-exact time conversion for timelines (CLAUDE.md §6: frame-exact cuts).

Projects store ms; NLE timelines need integer frames. Conversion must be deterministic and
consistent across the renderer and every exporter, so all of them use these functions.
"""

from __future__ import annotations

from fractions import Fraction

# NTSC-style rates phones record at, mapped to exact rationals.
_EXACT = {29.97: Fraction(30000, 1001), 59.94: Fraction(60000, 1001), 23.976: Fraction(24000, 1001)}


def exact_rate(fps: float) -> Fraction:
    for approx, exact in _EXACT.items():
        if abs(fps - approx) < 0.01:
            return exact
    return Fraction(fps).limit_denominator(1001)


def ms_to_frame(ms: int, fps: float) -> int:
    """Nearest frame index for a time in ms (round half up — same rule as the renderer)."""
    if ms < 0:
        raise ValueError("ms must be >= 0")
    frames = Fraction(ms, 1000) * exact_rate(fps)
    return int(frames + Fraction(1, 2))


def frame_to_ms(frame: int, fps: float) -> int:
    if frame < 0:
        raise ValueError("frame must be >= 0")
    return int(Fraction(frame) / exact_rate(fps) * 1000 + Fraction(1, 2))
