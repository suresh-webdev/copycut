"""Opt-in V24/V33 reference rise diagnostics. No timeline or media edits."""

import argparse
import json
import os
import subprocess
from itertools import pairwise
from pathlib import Path
from typing import NotRequired, TypedDict, cast

import numpy as np

from .localized_rises import LocalizedLead, localized_rises
from .rise_models import RiseFit, decode_fit, fit


class FitEvidence(TypedDict):
    fit: NotRequired[RiseFit | None]
    staticMAE: NotRequired[float | None]
    status: NotRequired[str]


class SubjectLead(FitEvidence):
    start: int
    cut: int
    settled: int


class BandedBlend(FitEvidence):
    start: int
    end: int
    direction: str
    cv_improvement: float
    row_breaks: list[float]
    opacity: list[list[float]]
    cv_mae: list[float]
    motionStart: NotRequired[int | None]


class RiseReport(TypedDict):
    reference: str
    subjectLeads: list[SubjectLead]
    bandedBlends: list[BandedBlend]
    localizedLeads: list[LocalizedLead]


def decode_proxy(file: Path) -> np.ndarray:
    r = subprocess.check_output(
        [
            os.environ.get("FFMPEG", "ffmpeg"),
            "-v",
            "error",
            "-i",
            file,
            "-vf",
            "fps=30,scale=48:64",
            "-pix_fmt",
            "rgb24",
            "-f",
            "rawvideo",
            "pipe:1",
        ]
    )
    return cast(
        np.ndarray,
        np.frombuffer(r, np.uint8).reshape(-1, 64, 48, 3)[:, :, 5:-5].astype(np.float32) / 255,
    )


def discover(a: np.ndarray) -> list[tuple[int, int, str, list[float], list[float]]]:
    out = []
    for s in range(5, len(a) - 11):
        # The active image must hold nearly still while compositing. Restrict this
        # model to that regime instead of imposing it on the moving V24 wipes.
        early = a[s : s + 3]
        if (
            np.mean(np.abs(early[0] - early[1])) > 0.030
            or np.mean(np.abs(early[1] - early[2])) > 0.030
        ):
            continue
        A = np.mean(a[s - 5 : s - 2], 0)
        for e in range(s + 4, s + 9):
            B = np.mean(a[e : e + 3], 0)
            D = B - A
            if np.mean(np.abs(D)) < 0.070 or np.mean(np.abs(a[e] - a[e + 2])) > 0.035:
                continue
            E = np.sum(D * D, axis=(1, 2))
            P = np.sum((a[s - 1 : e + 1] - A) * D, axis=(2, 3))

            def alpha(rows: slice, lo: int, hi: int, P: np.ndarray, E: np.ndarray) -> np.ndarray:
                return cast(np.ndarray, P[rows, lo:hi].sum(axis=-1) / max(E[lo:hi].sum(), 1e-6))

            for reverse in (False, True):
                if reverse:
                    P = P[:, ::-1]
                    E = E[::-1]
                top = alpha(slice(None), 0, 20, P, E)
                bot = alpha(slice(None), 52, 64, P, E)
                # A spatial reveal holds early, then the uncovered side fades in.
                if np.max(top[1:3]) > 0.18 or np.min(bot[1:3]) < 0.82 or bot[0] > 0.96:
                    continue
                if not (0.29 <= top[-2] <= 0.90 and top[-1] >= 0.92 and top[-2] - top[2] >= 0.27):
                    continue
                if np.min(np.diff(top[1:])) < -0.11:
                    continue
                if np.max(np.abs(a[e] - B).mean(axis=(1, 2)).reshape(4, 16).mean(1)) > 0.048:
                    continue
                out.append(
                    (
                        s,
                        e,
                        "down" if reverse else "up",
                        np.round(top, 2).tolist(),
                        np.round(bot, 2).tolist(),
                    )
                )
    return out


def fit_bands(a: np.ndarray, s: int, e: int, direction: str) -> BandedBlend | None:
    if direction == "down":
        a = a[:, ::-1]
    F = a[s:e]
    A = a[s - 5 : s - 2].mean(axis=0)
    B = a[e : e + 3].mean(axis=0)
    D = B - A
    H = A.shape[0]
    outcomes = []
    for parity in (0, 1):
        X = F[:, :, parity::2] - A[None, :, parity::2]
        V = D[:, parity::2]
        P = np.sum(X * V[None], axis=(2, 3))
        E = np.sum(V * V, axis=(1, 2))

        def scalar(lo: int, hi: int, f: int, P: np.ndarray = P, E: np.ndarray = E) -> float:
            return float(np.clip(P[f, lo:hi].sum() / max(E[lo:hi].sum(), 1e-6), 0, 1))

        def loss(v: np.ndarray, f: int, P: np.ndarray = P, E: np.ndarray = E) -> float:
            return float(np.sum(E * v * v - 2 * P[f] * v))

        codes = []
        for q in range(H // 4, 3 * H // 4, 2):
            for k in range(q + 4, H - 4, 2):
                v = np.array([0.0] * q + [scalar(q, k, 0)] * (k - q) + [scalar(k, H, 0)] * (H - k))
                codes.append((loss(v, 0), q, k, v))
        _, q, k, lead = min(codes, key=lambda z: z[0])
        if not (0.13 < lead[q] < 0.78 and lead[k] > 0.80):
            return None
        coord = np.arange(H)
        masks = [(coord >= j).astype(float) for j in range(H + 1)] + [
            (coord < j).astype(float) for j in range(H + 1)
        ]
        errors = np.zeros(4)
        values = []
        other = 1 - parity
        for f in range(len(F)):
            fade = float(
                np.clip(
                    np.sum((P[f] - E * lead) * (1 - lead)) / max(np.sum(E * (1 - lead) ** 2), 1e-6),
                    0,
                    1,
                )
            )
            opacity = lead + (1 - lead) * fade
            fixed = scalar(0, H, f)
            simple = (
                np.full(H, float(fixed >= 0.5)),
                min(masks, key=lambda v: loss(v, f)),
                np.full(H, fixed),
            )
            for i, v in enumerate((*simple, opacity)):
                pred = A[:, other::2] + D[:, other::2] * v[:, None, None]
                errors[i] += np.abs(F[f, :, other::2] - pred).mean() / len(F)
            values.append([float(opacity[i]) for i in (0, q, k)])
        best = np.min(errors[:3])
        if best - errors[3] < 0.003 or errors[3] > 0.9 * best:
            return None
        outcomes.append((float(1 - errors[3] / best), q, k, values, errors.tolist()))
    score, q, k, values, err = min(outcomes, key=lambda x: x[0])
    if any(abs(x - y) > 4 for x, y in zip(outcomes[0][1:3], outcomes[1][1:3], strict=True)):
        return None
    return BandedBlend(
        start=s,
        end=e,
        direction=direction,
        cv_improvement=round(score, 4),
        row_breaks=[q / H, k / H],
        opacity=np.around(values, 3).tolist(),
        cv_mae=np.around(err, 5).tolist(),
    )


def banded_blends(a: np.ndarray) -> tuple[int, list[BandedBlend]]:
    proposed = discover(a)
    results = [d for s, e, b, *_ in proposed if (d := fit_bands(a, s, e, b)) is not None]
    keep: list[BandedBlend] = []
    for c in sorted(results, key=lambda x: x["cv_improvement"], reverse=True):
        if not any(c["start"] < v["end"] and v["start"] < c["end"] for v in keep):
            keep.append(c)
    return len(proposed), sorted(keep, key=lambda x: x["start"])


def motion_onset(frames: np.ndarray, blend_start: int, direction: str) -> int | None:
    """Return the first moving frame on the existing 30 fps RGB proxy, if supported.

    Frames are normalized to [0, 1]. This refines an accepted banded blend; it
    must not propose independent effects. For both directions the entry edge
    is oriented last. Require a contiguous, advancing edge and a quiet far
    side, so a scene cut, brief flash, or a single noisy row cannot extend it.
    """
    if frames.ndim != 4 or frames.shape[1] < 8 or direction not in ("up", "down"):
        return None
    first = max(1, blend_start - 10)
    if blend_start - first < 4 or blend_start >= len(frames):
        return None
    window = frames[first - 1 : blend_start + 1].astype(np.float32, copy=False)
    if direction == "down":
        window = window[:, ::-1]
    row_change = np.abs(np.diff(window, axis=0)).mean(axis=(2, 3))
    bands = np.stack([rows.mean(axis=1) for rows in np.array_split(row_change, 8, axis=1)], axis=1)
    fronts: list[tuple[int, int]] = []
    for index in range(len(bands) - 1, -1, -1):
        band = bands[index]
        quiet = float(np.median(band[:4]))
        hot = band >= max(0.035, quiet + 0.025)
        if quiet > 0.030 or np.max(band[:4]) > 0.060 or not hot[-1]:
            break
        edge = 7
        while edge > 4 and hot[edge - 1]:
            edge -= 1
        fronts.append((first + index, edge))
    fronts.reverse()
    if len(fronts) < 5 or fronts[0][1] != 7 or fronts[-1][1] > 5:
        return None
    if any(new > old + 1 for (_, old), (_, new) in pairwise(fronts)):
        return None
    return fronts[0][0]


def verdict(fit: RiseFit | None, static: float) -> str:
    if fit is None:
        return "no_motion_fit"
    dy = [p[4] for p in fit["params"][:-1]]
    if sum(v >= 0.08 for v in dy) < 2 or fit["fitted"] > 0.80 * fit["baseline"]:
        return "weak_translation"
    if static - fit["fitted"] < 0.004 or fit["fitted"] > 0.90 * static:
        return "stationary_plate_comparable"
    return "moving_rise"


def subject_lead_proposals(proxy: np.ndarray) -> list[SubjectLead]:
    d = (
        np.abs(np.diff(proxy.astype(np.float32), axis=0))
        .mean(axis=(2, 3))
        .reshape(-1, 8, 8)
        .mean(2)
    )
    t = d[:, :4].mean(1)
    g = proxy[:, :24].mean(axis=3)
    sharpness = np.abs(np.diff(g, axis=1)).mean(axis=(1, 2)) / np.maximum(
        0.001, np.abs(np.diff(g, axis=2)).mean(axis=(1, 2))
    )
    out: list[SubjectLead] = []
    for ci in range(9, len(d) - 9):
        if t[ci] < 0.18 or t[ci] < 3 * max(0.02, np.median(t[ci - 3 : ci])):
            continue
        lead = d[ci - 9 : ci]
        baseline = float(np.median(lead[:2, 7]))
        begins = np.flatnonzero(
            (lead[:, 7] >= max(0.05, baseline + 0.029))
            & (lead[:, 7] - lead[:, :4].mean(1) >= 0.041)
            & (lead[:, 5] < 0.039)
            & (lead[:, :4].mean(1) < 0.032)
        )
        if not begins.size:
            continue
        i = int(begins[0])
        rise = lead[i:]
        length = len(rise)
        if not 4 <= length <= 9 or np.count_nonzero(rise[:, 6:].max(1) > 0.045) < length - 1:
            continue
        # An ordinary cut or bottom strip jump does not spread upwards over several frames.
        if rise[0, 6] > 0.048 or np.count_nonzero(rise[-3:, 4:6].mean(1) > 0.041) < 2:
            continue
        if np.mean(rise[:3, :3]) > 0.032:
            continue
        cut = ci + 1
        # Once the background changes, the vertical streak clears. Evaluate against
        # the texture the shot holds a few frames later, not an absolute edge metric.
        clear = float(np.median(sharpness[cut + 5 : cut + 9]))
        burst = float(np.min(sharpness[cut - 2 : cut + 2]))
        if clear < 1.30 * max(0.1, burst):
            continue
        settled = next(
            (
                k
                for k in range(cut + 2, cut + 8)
                if min(sharpness[k : k + 2]) >= 0.93 * clear and t[k - 1] < 0.067
            ),
            None,
        )
        if settled is None:
            continue
        out.append({"start": cut - length, "cut": cut, "settled": settled})
    return out


def inspect(path: Path) -> RiseReport:
    proxy = decode_proxy(path)
    leads = subject_lead_proposals(proxy)
    bands = banded_blends(proxy)[1]
    for band in bands:
        band["motionStart"] = motion_onset(proxy, band["start"], band["direction"])
    if leads or any(b.get("motionStart") is not None and b["direction"] == "up" for b in bands):
        images = decode_fit(path)
        for lead in leads:
            score_fit(lead, images, lead["start"], lead["cut"], lead["settled"])
        for band in bands:
            start = band.get("motionStart")
            if start is not None and band["direction"] == "up":
                score_fit(band, images, start, band["start"], band["end"])
    return {
        "reference": path.name,
        "subjectLeads": leads,
        "bandedBlends": bands,
        "localizedLeads": localized_rises(proxy),
    }


def score_fit(event: FitEvidence, frames: np.ndarray, start: int, blend: int, end: int) -> None:
    moving = fit(frames, start, blend, end)
    stationary = fit(frames, start, blend, end, allow_shift=False)
    event["fit"] = moving
    event["staticMAE"] = stationary["fitted"] if stationary else None
    event["status"] = verdict(moving, stationary["fitted"]) if moving and stationary else "unfit"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("references", type=Path, nargs="+")
    for path in parser.parse_args().references:
        print(json.dumps(inspect(path)), flush=True)


if __name__ == "__main__":
    main()
