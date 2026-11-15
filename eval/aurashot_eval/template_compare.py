"""Score an automatically analysed template against a hand-made answer key (CLAUDE.md §7).

    python -m aurashot_eval.template_compare --key KEY.json --auto AUTO.json [--thresholds FILE]

Metrics: cut recall within ±1 frame and false cut rate (cut-out layers are excluded: the
analyzer does not detect them), text exact match, text position error, and how many layers
carry a mask. Exits non-zero when a metric is below its threshold.
"""

from __future__ import annotations

import argparse
import json
import tomllib
from dataclasses import asdict, dataclass
from importlib import resources
from pathlib import Path
from typing import Any

from aurashot_eval.cuts import score_cuts


@dataclass(frozen=True, slots=True)
class TemplateScore:
    cuts_true: int
    cuts_found: int
    cut_recall: float  # share of true cuts found within ±1 frame
    false_cut_rate: float
    text_true: int
    text_exact: float  # share of the key's texts found with the same characters
    text_position_error: float  # mean centre distance of matched texts, in frame heights
    masks_true: int
    masks_found: int


def _frame(ms: int, fps: float) -> int:
    return int((2 * ms * round(fps) + 1000) // 2000)


def _clips(template: dict[str, Any]) -> list[dict[str, Any]]:
    return [la for la in template["layers"] if la["type"] == "video_region" and "cutout" not in la]


def compare(key: dict[str, Any], auto: dict[str, Any]) -> TemplateScore:
    fps = key["meta"]["fps"]
    cuts = score_cuts(
        [_frame(la["startMs"], fps) for la in _clips(key)],
        [_frame(la["startMs"], auto["meta"]["fps"]) for la in _clips(auto)],
        tol_frames=1,
    )
    key_texts = [la for la in key["layers"] if la["type"] == "text"]
    found = {la["text"].strip().upper(): la for la in auto["layers"] if la["type"] == "text"}
    matched = [
        (k, found[k["text"].strip().upper()])
        for k in key_texts
        if k["text"].strip().upper() in found
    ]
    aspect = key["meta"]["width"] / key["meta"]["height"]  # x distances in frame heights
    errors = [
        (
            ((k["position"]["x"] - a["position"]["x"]) * aspect) ** 2
            + (k["position"]["y"] - a["position"]["y"]) ** 2
        )
        ** 0.5
        for k, a in matched
        if "position" in k and "position" in a
    ]
    return TemplateScore(
        cuts_true=cuts.n_true,
        cuts_found=cuts.n_pred,
        cut_recall=round(cuts.recall_within_tol, 4),
        false_cut_rate=round(cuts.false_cut_rate, 4),
        text_true=len(key_texts),
        text_exact=round(len(matched) / len(key_texts), 4) if key_texts else 1.0,
        text_position_error=round(sum(errors) / len(errors), 4) if errors else 0.0,
        masks_true=sum(1 for la in _clips(key) if "mask" in la),
        masks_found=sum(1 for la in _clips(auto) if "mask" in la),
    )


def failures(score: TemplateScore, thresholds: dict[str, float]) -> list[str]:
    """Human-readable list of metrics below their threshold (empty = pass)."""
    out = []
    if score.cut_recall < thresholds["cut_recall_min"]:
        out.append(f"cut recall {score.cut_recall} < {thresholds['cut_recall_min']}")
    if score.false_cut_rate > thresholds["false_cut_rate_max"]:
        out.append(f"false cut rate {score.false_cut_rate} > {thresholds['false_cut_rate_max']}")
    if score.text_exact < thresholds["text_exact_min"]:
        out.append(f"text exact match {score.text_exact} < {thresholds['text_exact_min']}")
    if score.text_position_error > thresholds["text_position_error_max"]:
        out.append(
            f"text position error {score.text_position_error} > "
            f"{thresholds['text_position_error_max']}"
        )
    return out


def load_thresholds(path: Path | None = None) -> dict[str, float]:
    if path is None:
        ref = resources.files("aurashot_eval").joinpath("thresholds.toml")
        text = ref.read_text("utf-8")
    else:
        text = path.read_text("utf-8")
    values: dict[str, float] = tomllib.loads(text)["analyzer"]
    return values


def main() -> None:
    ap = argparse.ArgumentParser(description="Score an analysed template against its answer key.")
    ap.add_argument("--key", type=Path, required=True)
    ap.add_argument("--auto", type=Path, required=True)
    ap.add_argument("--thresholds", type=Path, default=None)
    args = ap.parse_args()
    score = compare(
        json.loads(args.key.read_text("utf-8")), json.loads(args.auto.read_text("utf-8"))
    )
    for name, value in asdict(score).items():
        print(f"{name:22} {value}")
    problems = failures(score, load_thresholds(args.thresholds))
    if problems:
        raise SystemExit("BELOW THRESHOLD: " + "; ".join(problems))
    print("all analyzer metrics meet their thresholds")


if __name__ == "__main__":
    main()
