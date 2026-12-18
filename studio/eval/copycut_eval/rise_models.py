"""Offline render-fit comparisons for compound transitions."""

import subprocess
from pathlib import Path
from typing import TypedDict, cast

import numpy as np


class RiseFit(TypedDict):
    params: list[list[float]]
    baseline: float
    fitted: float


def decode_fit(file: Path) -> np.ndarray:
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-threads",
        "1",
        "-i",
        str(file),
        "-vf",
        "fps=30,scale=80:60",
        "-pix_fmt",
        "rgb24",
        "-f",
        "rawvideo",
        "pipe:1",
    ]
    return cast(
        np.ndarray,
        np.frombuffer(subprocess.check_output(cmd), np.uint8).reshape(-1, 60, 80, 3) / 255.0,
    )


def smooth(t: np.ndarray) -> np.ndarray:
    t = np.clip(t, 0, 1)
    return cast(np.ndarray, t * t * (3 - 2 * t))


def fit(
    frames: np.ndarray, start: int, blend_start: int, end: int, *, allow_shift: bool = True
) -> RiseFit | None:
    """Fit the displaced plate and a soft convex edge; score on withheld columns."""
    h, w = frames.shape[1:3]
    A = frames[start - 1]
    B = np.median(frames[end : end + 3], axis=0)
    y = (np.arange(h)[:, None] + 0.5) / h
    x = (np.arange(w)[None, :] + 0.5) / w
    shifts = np.arange(0, max(1, round(0.55 * h)) + 1) / h if allow_shift else np.zeros(1)
    shifted = [B[np.maximum(0, np.arange(h) - i)] for i in range(len(shifts))]
    blur = max(0.025, 1.5 / h)

    def learn(holdout: int) -> list[tuple[np.ndarray, float, float]] | None:
        # Search backwards, anchoring at the known settled plate.
        last = np.array([0.76, 0.20, 0.5, 0.17, 0.0])
        out = []
        for t in range(blend_start, start - 1, -1):
            F = frames[t]
            p = last + np.array(
                [
                    (0.045 if t < blend_start else 0),
                    -0.01,
                    0,
                    0,
                    (0.05 if t < blend_start else 0),
                ]
            )
            p[0] = min(1.18, p[0])
            p[4] = min(shifts[-1], p[4])
            # A weak fit will not replace the existing banded blend.
            if t == start:
                p[0] = max(p[0], 0.98)
            iy = np.arange(h) >= int(0.50 * h)
            tr = (np.arange(w) % 3) != holdout
            test = ~tr

            def residual(
                q: np.ndarray,
                cols: np.ndarray,
                t: int = t,
                last: np.ndarray = last,
                F: np.ndarray = F,
                iy: np.ndarray = iy,
            ) -> float:
                shoulder, depth, center, width, shift = q
                if not (
                    0.58 <= shoulder <= 1.18
                    and 0 <= depth <= 0.32
                    and 0.25 <= center <= 0.75
                    and 0.07 <= width <= 0.32
                    and 0 <= shift <= shifts[-1]
                ):
                    return float("inf")
                if t < blend_start and (
                    q[0] < last[0] - 0.008
                    or q[0] - q[1] < last[0] - last[1] - 0.008
                    or q[4] < last[4] - 0.008
                    or q[4] > last[4] + 0.1334
                ):
                    return float("inf")
                if t == blend_start and shift != 0:
                    return float("inf")
                plate = shifted[round(shift * h)]
                a = 0.97 * smooth(
                    (y - shoulder + depth * np.exp(-0.5 * ((x - center) / width) ** 2) + blur)
                    / (2 * blur)
                )
                error = (F - A - (plate - A) * a[:, :, None])[iy][:, cols]
                return float(np.mean(np.abs(error)))

            grid = [
                [0, -0.06, 0.06, -0.12, 0.12],
                [0, -0.06, 0.06, -0.12, 0.12],
                [0, -0.065, 0.065],
                [0, -0.05, 0.05],
                [0, -0.05, 0.05, -0.1, 0.1, -0.15, 0.15],
            ]
            for factor in (1, 0.5, 0.25):
                for k, steps in enumerate(grid):
                    options = []
                    for delta in steps:
                        q = p.copy()
                        q[k] += delta * factor
                        options.append(q)
                    p = min(options, key=lambda q: residual(q, tr))
            error = residual(p, test)
            if not np.isfinite(error):
                return None
            old = float(np.abs(F - A)[iy][:, test].mean())
            out.append((p.copy(), old, error))
            last = p
        return out[::-1]

    fits = [batch for i in range(3) if (batch := learn(i)) is not None]
    if len(fits) != 3:
        return None
    params = np.median([np.array([a[0] for a in batch]) for batch in fits], axis=0)
    old, new = (float(np.mean([[p[k] for p in batch[:-1]] for batch in fits])) for k in (1, 2))
    return {"params": params.round(4).tolist(), "baseline": old, "fitted": new}
