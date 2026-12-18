"""Score frozen foreground-rise JSONL against independently reviewed 30 fps proxy frames."""

import argparse
import json
from pathlib import Path
from typing import Literal, TypedDict

FRAMES = ("firstVisible", "cut", "settled")
WHIP_FIELDS = ("firstMatched", "backgroundChange", "settled")
Detector = Literal["localized", "whip"]


class ClipScore(TypedDict):
    reference: str
    status: str
    predictions: int
    frameError: dict[str, int] | None


def _frames(obj: object, fields: tuple[str, str, str] = FRAMES) -> dict[str, int]:
    if not isinstance(obj, dict):
        raise ValueError(f"expected {', '.join(fields)} frame indices")
    if any(type(obj.get(key)) is not int or obj[key] < 0 for key in fields):
        raise ValueError("frame indices must be nonnegative integers")
    first, cut, settled = fields
    if not obj[first] < obj[cut] <= obj[settled]:
        raise ValueError(f"expected {first} < {cut} <= {settled}")
    return dict(zip(FRAMES, (obj[key] for key in fields), strict=True))


def score(
    labels: dict[str, object],
    reports: list[object],
    tolerance: int,
    *,
    detector: Detector = "localized",
) -> tuple[str, list[ClipScore]]:
    """Score short, isolated clips with either one labeled rise or no rise."""
    if not labels or tolerance < 0:
        raise ValueError("provide at least one label and a nonnegative tolerance")
    report_key = "whipLeads" if detector == "whip" else "localizedLeads"
    fields = WHIP_FIELDS if detector == "whip" else FRAMES
    by_name: dict[str, list[dict[str, int]]] = {}
    for row in reports:
        if not isinstance(row, dict) or not isinstance(row.get("reference"), str):
            raise ValueError("every detector row needs a reference filename")
        name = row["reference"]
        if name in by_name:
            raise ValueError(f"duplicate detector result: {name}")
        predictions = row.get(report_key)
        if not isinstance(predictions, list):
            raise ValueError(f"missing {report_key} list: {name}")
        by_name[name] = [_frames(p, fields) for p in predictions]
    missing = sorted(labels.keys() - by_name.keys())
    extra = sorted(by_name.keys() - labels.keys())
    if missing or extra:
        raise ValueError(f"labels and reports must match; missing={missing}, unlabeled={extra}")

    results: list[ClipScore] = []
    for name, truth in labels.items():
        predictions = by_name[name]
        error = None
        if truth is None:
            status = "false_alarm" if predictions else "clear"
        else:
            expected = _frames(truth)
            if not predictions:
                status = "miss"
            elif len(predictions) != 1:
                status = "extra_predictions"
            else:
                error = {key: predictions[0][key] - expected[key] for key in FRAMES}
                status = "match" if max(map(abs, error.values())) <= tolerance else "timing_miss"
        results.append(
            dict(reference=name, status=status, predictions=len(predictions), frameError=error)
        )
    if any(row["status"] not in ("match", "clear") for row in results):
        return "fail", results
    return (
        "pass" if any(label is not None for label in labels.values()) else "negative_only"
    ), results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "labels", type=Path, help="JSON mapping reference basenames to frame labels or null"
    )
    parser.add_argument("report", type=Path, help="detector JSONL output")
    parser.add_argument(
        "--tolerance", type=int, default=2, help="allowed error per marker, in frames"
    )
    parser.add_argument(
        "--detector",
        choices=("localized", "whip"),
        default="localized",
        help="score reference_rises localized leads (default) or whip_rises output",
    )
    args = parser.parse_args()
    try:
        labels = json.loads(args.labels.read_text())
        if not isinstance(labels, dict):
            raise ValueError("labels must be a JSON object")
        rows = [json.loads(line) for line in args.report.read_text().splitlines() if line.strip()]
        verdict, clips = score(labels, rows, args.tolerance, detector=args.detector)
    except (OSError, ValueError) as e:
        parser.error(str(e))
    print(
        json.dumps(
            {"verdict": verdict, "toleranceFrames": args.tolerance, "clips": clips}, indent=2
        )
    )
    raise SystemExit({"pass": 0, "fail": 1, "negative_only": 2}[verdict])


if __name__ == "__main__":
    main()
