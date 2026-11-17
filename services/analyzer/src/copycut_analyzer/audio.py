"""Beats of the soundtrack (CLAUDE.md §5.1 step 6), in plain Python.

ffmpeg splits the audio into frequency bands (profiles.decode_audio_bands). The onset curve is
a log-spectral flux: the mean over bands of the rise in log energy (dB) from one step to the
next. Working per band in dB matters: a hi-hat or snare rise is invisible in the broadband
energy, which the bass dominates, and that made the old energy-only curve lock onto off-beats.

Tempo comes from the autocorrelation of that curve. Beats are then chosen GLOBALLY by dynamic
programming (Ellis 2007, the method librosa uses): every step scores its onset strength plus
the best previous beat, minus a penalty for an interval that differs from the tempo period.
A greedy tracker that starts on the strongest early onset and follows it locally cannot
recover once it starts on an off-beat, nor follow the phase shifts this kind of edit has
between sections; that was the cause of the ~0.3 s phase error on the benchmark.
"""

from __future__ import annotations

import math
import statistics
from array import array

HOP = 128  # samples per analysis step


def band_energies(pcm: bytes, channels: int) -> list[list[float]]:
    """Mean power per HOP samples for each band of interleaved 16-bit little-endian PCM."""
    samples = array("h")
    usable = len(pcm) - len(pcm) % (2 * channels)
    samples.frombytes(pcm[:usable])
    out = []
    for c in range(channels):
        band = samples[c::channels]
        out.append(
            [
                sum(s * s for s in band[i : i + HOP]) / HOP
                for i in range(0, len(band) - HOP + 1, HOP)
            ]
        )
    return out


def onset_envelope(energies: list[list[float]], floor_db: float) -> list[float]:
    """Onset strength per step: mean positive rise of log band energy, lightly smoothed.

    Each band is clipped `floor_db` below its loudest step so that near-silent noise does not
    produce huge log rises.
    """
    if not energies or not energies[0]:
        return []
    steps = min(len(e) for e in energies)
    db_bands, floors = [], []
    for e in energies:
        db = [10 * math.log10(max(v, 1e-10)) for v in e[:steps]]
        floor = max(db) - floor_db
        db_bands.append([max(v, floor) for v in db])
        floors.append(floor)
    flux = [0.0] + [
        sum(max(0.0, b[i] - b[i - 1]) for b in db_bands) / len(db_bands) for i in range(1, steps)
    ]
    # A track cut from a longer song starts at full level out of digital silence. That jump is
    # the edit point, not a hit, and its size is set by floor_db, not by the music (on the
    # benchmark it was the largest onset of the intro and pulled the beat phase ~150 ms off).
    # The first step out of silence is a partial window, so the step after it still measures
    # the start: neither counts.
    first = next(
        (i for i in range(steps) if any(b[i] > f for b, f in zip(db_bands, floors, strict=True))),
        steps,
    )
    if first > 0:
        for i in range(first, min(first + 2, steps)):
            flux[i] = 0.0
    # light smoothing so a hit split across two steps counts once
    return [
        (flux[max(i - 1, 0)] + 2 * flux[i] + flux[min(i + 1, steps - 1)]) / 4 for i in range(steps)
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


def beat_steps(env: list[float], period: float, tightness: float) -> list[int]:
    """Beat positions (steps) maximising onset strength at beats minus interval penalties."""
    n = len(env)
    sd = statistics.pstdev(env)
    if n == 0 or period < 2 or sd == 0:
        return []
    # onset strength smoothed with a narrow Gaussian (sigma = period / 32, as in Ellis 2007)
    reach = round(period)
    kernel = [math.exp(-0.5 * (d * 32 / period) ** 2) for d in range(-reach, reach + 1)]
    local = [
        sum(
            kernel[d + reach] * env[i + d]
            for d in range(max(-reach, -i), min(reach, n - 1 - i) + 1)
        )
        / sd
        for i in range(n)
    ]
    score = [0.0] * n
    back = [-1] * n
    far, near = round(2 * period), max(1, round(period / 2))
    for i in range(n):
        best, prev = 0.0, -1
        for p in range(max(0, i - far), i - near + 1):
            s = score[p] - tightness * math.log((i - p) / period) ** 2
            if s > best:
                best, prev = s, p
        score[i] = local[i] + best
        back[i] = prev
    # last beat: the latest local maximum of the cumulative score that is not weak
    peaks = [i for i in range(1, n - 1) if score[i - 1] <= score[i] > score[i + 1]]
    if not peaks:
        return []
    strong = 0.5 * statistics.median(score[i] for i in peaks)
    beats = [max(i for i in peaks if score[i] >= strong)]
    while back[beats[-1]] >= 0:
        beats.append(back[beats[-1]])
    beats.reverse()
    # drop weak beats at the ends (silence before the music starts or after it stops)
    rms = math.sqrt(sum(local[b] ** 2 for b in beats) / len(beats))
    while beats and local[beats[0]] < 0.5 * rms:
        beats.pop(0)
    while beats and local[beats[-1]] < 0.5 * rms:
        beats.pop()
    return beats


def analyze_audio(
    pcm: bytes, channels: int, sample_rate: int, cfg: dict[str, float]
) -> tuple[float | None, list[int]]:
    """(bpm, beat times in ms) from band-split PCM. (None, []) for silence or no audio."""
    env = onset_envelope(band_energies(pcm, channels), cfg["floor_db"])
    steps_per_s = sample_rate / HOP
    bpm = tempo(env, steps_per_s, cfg["min_bpm"], cfg["max_bpm"])
    if bpm is None:
        return None, []
    steps = beat_steps(env, steps_per_s * 60 / bpm, cfg["tightness"])
    # A step's energy covers samples [i*HOP, (i+1)*HOP): an onset found there lies, on
    # average, at the window's centre, so step i is time (i + 0.5) * HOP.
    return round(bpm, 2), [round((s + 0.5) / steps_per_s * 1000) for s in steps]
