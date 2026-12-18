"""Cut detection metric (CLAUDE.md §7): % of true cuts found within ±N frames, false cut rate.

One-to-one matching: each predicted cut can satisfy at most one true cut, so a detector can't
score well by spraying predictions around every boundary. Count the maximum
number of compatible pairs, not the pairs with the smallest timing errors.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class CutScore:
    n_true: int
    n_pred: int
    hits: int
    recall_within_tol: float  # "% cuts within ±1 frame"
    false_cut_rate: float  # unmatched predictions / predictions


def score_cuts(true_frames: list[int], pred_frames: list[int], tol_frames: int = 1) -> CutScore:
    truth = sorted(true_frames)
    preds = sorted(pred_frames)
    n_true, n_pred = len(truth), len(preds)
    t = p = hits = 0
    while t < n_true and p < n_pred:
        delta = preds[p] - truth[t]
        if delta < -tol_frames:
            # This prediction is too early for this truth and every later one.
            p += 1
        elif delta > tol_frames:
            # This truth is too early for this prediction and every later one.
            t += 1
        else:
            # Matching the earliest compatible pair cannot reduce the total:
            # any two crossing matches can be swapped within the same tolerance.
            # Taking the nearest prediction can instead strand the next truth.
            hits += 1
            t += 1
            p += 1
    return CutScore(
        n_true=n_true,
        n_pred=n_pred,
        hits=hits,
        recall_within_tol=hits / n_true if n_true else 1.0,
        false_cut_rate=(n_pred - hits) / n_pred if n_pred else 0.0,
    )
