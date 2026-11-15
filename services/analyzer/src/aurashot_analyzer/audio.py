"""Beats of the soundtrack (CLAUDE.md §5.1 step 6), in plain Python.

Onset strength comes from rises in short-time energy, tempo from the autocorrelation of that
curve, and beat times from following its peaks at roughly one tempo period apart. Each beat is
re-anchored on the nearest onset, so a track whose phase shifts between sections is still
followed. This is a baseline: it has no spectral analysis and suits percussive music best.
"""

from __future__ import annotations

import itertools
import math
from array import array

HOP = 128  # samples per analysis step


def onset_envelope(pcm: bytes) -> list[float]:
    """Onset strength per HOP samples from mono 16-bit little-endian PCM."""
    samples = array("h")
    samples.frombytes(pcm[: len(pcm) - len(pcm) % 2])
    energy = [
        math.log1p(sum(s * s for s in samples[i : i + HOP]) / HOP)
        for i in range(0, len(samples) - HOP + 1, HOP)
    ]
    rises = [0.0] + [max(0.0, b - a) for a, b in itertools.pairwise(energy)]
    # light smoothing so a hit split across two steps counts once
    return [
        (rises[max(i - 1, 0)] + 2 * rises[i] + rises[min(i + 1, len(rises) - 1)]) / 4
        for i in range(len(rises))
    ]


def tempo(env: list[float], steps_per_s: float, min_bpm: float, max_bpm: float) -> float | None:
    """Tempo in BPM from the strongest repeat period of the onset curve."""
    lo = max(1, int(steps_per_s * 60 / max_bpm))
    hi = min(len(env) // 2, int(steps_per_s * 60 / min_bpm) + 1)
    if hi <= lo or not any(env):
        return None
    scores = {}
    for lag in range(lo, hi + 1):
        n = len(env) - lag
        scores[lag] = sum(env[i] * env[i + lag] for i in range(n)) / n
    best = max(scores, key=lambda lag: scores[lag])
    # refine between whole steps with a parabola through the peak and its neighbours
    a, b, c = scores.get(best - 1, scores[best]), scores[best], scores.get(best + 1, scores[best])
    shift = 0.5 * (a - c) / (a - 2 * b + c) if (a - 2 * b + c) else 0.0
    return 60 * steps_per_s / (best + shift)


def beat_times(env: list[float], steps_per_s: float, bpm: float) -> list[float]:
    """Beat times in seconds: peaks of the onset curve about one period apart."""
    period = steps_per_s * 60 / bpm
    if not env or period < 2:
        return []
    start = max(range(min(len(env), int(period) + 1)), key=lambda i: env[i])
    beats = [float(start)]
    reach = max(1, round(0.12 * period))
    while beats[-1] + period < len(env):
        centre = beats[-1] + period
        window = range(max(0, round(centre) - reach), min(len(env), round(centre) + reach + 1))
        # prefer strong onsets, and among them the one closest to where the beat is expected
        best = max(window, key=lambda i: env[i] * (1 - 0.5 * abs(i - centre) / reach))
        beats.append(float(best) if env[best] > 0 else centre)
    return [b / steps_per_s for b in beats]


def analyze_audio(
    pcm: bytes, sample_rate: int, min_bpm: float, max_bpm: float
) -> tuple[float | None, list[int]]:
    """(bpm, beat times in ms). (None, []) for silence or no audio."""
    env = onset_envelope(pcm)
    steps_per_s = sample_rate / HOP
    bpm = tempo(env, steps_per_s, min_bpm, max_bpm)
    if bpm is None:
        return None, []
    return round(bpm, 2), [round(t * 1000) for t in beat_times(env, steps_per_s, bpm)]
