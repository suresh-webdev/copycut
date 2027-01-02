"""Tune the phone onset detector against template cuts. Only aggregate scores leave memory."""

import json
import random
import subprocess
from pathlib import Path

import numpy as np


def example(path):
    audio = Path("apps/android/app/build/generated/bundled/music") / (path.stem + ".m4a")
    if not audio.exists():
        return None
    doc = json.loads(path.read_text())
    cuts = sorted(
        {
            layer["startMs"]
            for layer in doc["layers"]
            if layer["type"] == "video_region"
            and 0 < layer["startMs"] < 30000
            and "cutout" not in layer
        }
    )
    if not cuts:
        return None
    pcm = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(audio),
            "-t",
            "30",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-f",
            "f32le",
            "-",
        ]
    )
    samples = np.frombuffer(pcm, dtype="<f4")
    levels = np.abs(samples[: len(samples) // 1920 * 1920].reshape(-1, 1920)).mean(1)
    return levels, cuts, doc["meta"]["styleFamily"]


def score(row, params):
    levels, cuts, _ = row
    floor, ratio, gap = params
    threshold = np.maximum(
        levels.max() * floor, np.convolve(levels, np.ones(5) / 5, "valid")[:-2] * ratio
    )
    peaks = np.where((levels[5:-1] > threshold) & (levels[5:-1] >= levels[6:]))[0] + 5
    beats = []
    for i in peaks:
        if not beats or i * 20 - beats[-1] >= gap:
            beats.append(i * 20)
    remaining = beats.copy()
    for cut in cuts:
        if remaining:
            nearest = min(remaining, key=lambda b: abs(b - cut))
            if abs(nearest - cut) <= 120:
                remaining.remove(nearest)
    return 2 * (len(beats) - len(remaining)) / (len(cuts) + len(beats))


rows = [r for p in sorted(Path("templates").glob("*.json")) if (r := example(p))]
styles = [r[2] for r in rows]
test = random.Random(42).sample(  # noqa: S311
    [i for i, s in enumerate(styles) if styles.count(s) == 1], len(rows) - 20
)
train = sorted(set(range(len(rows))) - set(test))


def mean(ids, params):
    return np.mean([score(rows[i], params) for i in ids])


grid = [
    (f, r, g)
    for f in (0.08, 0.12, 0.18, 0.25)
    for r in (1.15, 1.3, 1.45, 1.6, 1.8)
    for g in (240, 360, 480, 600)
]
best = max(grid, key=lambda p: mean(train, p))
print(len(train), len(test))
for params in ((0.12, 1.45, 240), best):
    print(params, mean(train, params), mean(test, params))
