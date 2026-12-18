"""Review centered foreground rises before a multi-frame background whip."""

import argparse
import json
from itertools import pairwise
from pathlib import Path
from typing import TypedDict

import numpy as np


class WhipLead(TypedDict):
    firstMatched: int
    backgroundChange: int
    settled: int
    trackFrames: list[int]
    shifts: list[int]
    minCorrelation: float


class WhipCheck(TypedDict):
    settledCandidate: int
    backgroundChange: int | None
    reason: str
    trackFrames: list[int]
    shifts: list[int]


def _correlation(a: np.ndarray, b: np.ndarray) -> float:
    a = a - a.mean()
    b = b - b.mean()
    length = max(float(np.linalg.norm(a) * np.linalg.norm(b)), 1e-8)
    return float(np.sum(a * b) / length)


def whip_rises(proxy: np.ndarray, *, checks: list[WhipCheck] | None = None) -> list[WhipLead]:
    """Diagnose a narrow family on the inspector's 64 by 38 proxy. No render actions."""
    if proxy.ndim != 4 or proxy.shape[1:] != (64, 38, 3) or len(proxy) < 24:
        return []
    frames = proxy.mean(axis=3)
    top = frames[:, :16]
    delta = np.abs(np.diff(top, axis=0)).mean(axis=(1, 2))
    results: list[WhipLead] = []
    # Anchor after the whip, not on the visible flash at the start of the rise.
    for settled in (np.flatnonzero(delta > 0.085) + 1).tolist():
        if not 19 <= settled < len(frames) - 4:
            continue
        check: WhipCheck = {
            "settledCandidate": settled,
            "backgroundChange": None,
            "reason": "unsettled_incoming",
            "trackFrames": [],
            "shifts": [],
        }
        if checks is not None:
            checks.append(check)
        new = frames[settled + 1 : settled + 4].mean(axis=0)
        if min(_correlation(top[i], new[:16]) for i in range(settled, settled + 4)) < 0.94:
            continue
        check["reason"] = "no_distinct_stable_outgoing"
        old = top[settled - 18 : settled - 14].mean(axis=0)
        if (
            _correlation(old, new[:16]) > 0.82
            or min(_correlation(old, top[i]) for i in range(settled - 18, settled - 14)) < 0.94
        ):
            continue
        # Correlation preserves the old plate's structure through brightness flicker.
        change = next(
            (
                i
                for i in range(settled - 8, settled - 2)
                if all(_correlation(top[j], old) < 0.90 for j in range(i, i + 3))
            ),
            None,
        )
        check["reason"] = "no_sustained_background_change"
        if change is None:
            continue
        check["backgroundChange"] = change
        track: list[tuple[int, int, float]] = []
        for f in range(change - 9, change):
            if _correlation(top[f], old) < 0.89:
                continue
            scores = []
            for dy in range(39):
                end = min(45, 64 - dy)
                scores.append(
                    _correlation(new[15:end, 12:-12], frames[f, 15 + dy : end + dy, 12:-12])
                )
            dy = int(np.argmax(scores))
            if dy >= 2 and scores[dy] >= 0.36 and scores[dy] - scores[0] >= 0.12:
                track.append((f, dy, scores[dy]))
        shifts = [q[1] for q in track]
        # A held frame can repeat at publication frame rates, but a rise must still progress.
        check["trackFrames"] = [q[0] for q in track]
        check["shifts"] = shifts
        if len(shifts) < 4:
            check["reason"] = "too_few_matches"
        elif shifts[0] < 18 or shifts[-1] > 5:
            check["reason"] = "missing_travel_endpoints"
        elif any(a < b for a, b in pairwise(shifts)) or len(set(shifts)) < 4:
            check["reason"] = "no_progressive_rise"
        elif track[-1][0] < change - 3 or track[-1][0] - track[0][0] > len(track) + 1:
            check["reason"] = "track_has_gaps"
        else:
            check["reason"] = "accepted"
        if check["reason"] != "accepted":
            continue
        results.append(
            {
                "firstMatched": track[0][0],
                "backgroundChange": change,
                "settled": settled,
                "trackFrames": [q[0] for q in track],
                "shifts": shifts,
                "minCorrelation": round(min(q[2] for q in track), 3),
            }
        )
    return results


def main() -> None:
    from .reference_rises import decode_proxy

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("references", nargs="+", type=Path)
    parser.add_argument("--explain", action="store_true", help="include rejected candidates")
    args = parser.parse_args()
    for path in args.references:
        checks: list[WhipCheck] | None = [] if args.explain else None
        report: dict[str, object] = {
            "reference": path.name,
            "whipLeads": whip_rises(decode_proxy(path), checks=checks),
        }
        if checks is not None:
            report["whipChecks"] = checks
        print(json.dumps(report), flush=True)


if __name__ == "__main__":
    main()
