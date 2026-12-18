"""Diagnostic-only rise matching for a narrow subject over a nearly static plate."""

from typing import TypedDict

import numpy as np


class LocalizedLead(TypedDict):
    firstVisible: int
    firstMatched: int
    cut: int
    settled: int
    shifts: list[int]
    maxMatchError: float


def _match(rgb: np.ndarray, x: np.ndarray, y: np.ndarray, plate: np.ndarray) -> tuple[int, float]:
    """Compare the changed foreground pixels to the new shot at vertical offsets."""
    h = plate.shape[0]
    best = (0, float(np.abs(rgb - plate[y, x]).mean()))
    unchanged = best[1]
    for dy in range(1, min(int(y.min()) + 1, 3 * h // 4)):
        error = float(np.abs(rgb - plate[y - dy, x]).mean())
        if error < best[1]:
            best = dy, error
    if best[1] > min(0.045, unchanged * 0.55):
        return 0, best[1]
    return best


def localized_rises(proxy: np.ndarray) -> list[LocalizedLead]:
    if len(proxy) < 24:
        return []
    h, w = proxy.shape[1:3]
    count = h * w
    cut_strength = np.abs(np.diff(proxy, axis=0)).mean(axis=(1, 2, 3))
    proposals: list[LocalizedLead] = []
    for cut in (np.flatnonzero(cut_strength > 0.15) + 1).tolist():
        if not 13 <= cut <= len(proxy) - 11:
            continue
        old = np.median(proxy[cut - 13 : cut - 9], axis=0)
        new = np.median(proxy[cut + 8 : cut + 11], axis=0)
        if np.abs(proxy[cut - 13 : cut - 9] - old).mean() > 0.018:
            continue
        if np.abs(proxy[cut + 8 : cut + 11] - new).mean() > 0.018:
            continue
        if np.abs(new - old).mean() < 0.15:
            continue
        settled = next(
            (f for f in range(cut + 2, cut + 8) if np.abs(proxy[f : f + 2] - new).mean() < 0.019),
            None,
        )
        if settled is None:
            continue
        # First look where the frame differs from the old shot. Matching only those pixels
        # prevents the large still background from overwhelming a small moving subject.
        onset = None
        bottom_entered = False
        track: list[tuple[int, int, float, float]] = []
        for f in range(cut - 9, cut):
            delta = np.abs(proxy[f] - old).mean(axis=2)
            y, x = np.where(delta > 0.14)
            if (
                not 0.005 * count <= len(y) <= 0.20 * count
                or np.count_nonzero(delta < 0.055) < 0.75 * count
            ):
                continue
            if onset is None:
                onset = f
                bottom_entered = float(np.quantile(y, 0.15)) >= 0.80 * h
            dy, err = _match(proxy[f, y, x], x, y, new)
            if dy:
                track.append((f, dy, err, float(np.quantile(y, 0.15))))
        if onset is None or not bottom_entered or len(track) < 4:
            continue
        if track[-1][0] != cut - 1 or cut - track[0][0] != len(track) or track[0][0] - onset > 2:
            continue
        shifts = [row[1] for row in track]
        steps = -np.diff(shifts)
        travel = shifts[0] - shifts[-1]
        # Easing can make the first or last step much smaller than the others.
        # Reject a track dominated by a single jump rather than expecting constant speed.
        if min(steps) < 1 or 2 * max(steps) > travel or travel < h * 0.20:
            continue
        if shifts[-1] > h * 0.16 or track[0][3] - track[-1][3] < h * 0.18:
            continue
        proposals.append(
            {
                "firstVisible": onset,
                "firstMatched": track[0][0],
                "cut": cut,
                "settled": settled,
                "shifts": shifts,
                "maxMatchError": round(max(row[2] for row in track), 4),
            }
        )
    return proposals
