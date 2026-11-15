"""Cut detection metric (CLAUDE.md §7): % of true cuts found within ±N frames, false cut rate.

One-to-one matching: each predicted cut can satisfy at most one true cut, so a detector can't
score well by spraying predictions around every boundary.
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
    used = [False] * len(preds)
    hits = 0
    for t in truth:
        best: int | None = None
        for i, p in enumerate(preds):
            if used[i] or abs(p - t) > tol_frames:
                continue
            if best is None or abs(p - t) < abs(preds[best] - t):
                best = i
        if best is not None:
            used[best] = True
            hits += 1
    n_true, n_pred = len(truth), len(preds)
    return CutScore(
        n_true=n_true,
        n_pred=n_pred,
        hits=hits,
        recall_within_tol=hits / n_true if n_true else 1.0,
        false_cut_rate=(n_pred - hits) / n_pred if n_pred else 0.0,
    )
