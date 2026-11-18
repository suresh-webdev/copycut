"""Score an automatically analysed template against a hand-made answer key (CLAUDE.md §7).

    python -m copycut_eval.template_compare --key KEY.json --auto AUTO.json [--thresholds FILE]

Metrics: cut recall within ±1 frame and false cut rate (cut-out layers are scored on their
own in cutout_compare.py), transition type accuracy and false soft transitions, beat
alignment, clip startBeat recall, text exact match, position, timing, size and font, and how
many layers carry a mask. Exits non-zero when a metric is worse than its threshold.
"""

from __future__ import annotations

import argparse
import itertools
import json
import statistics
import tomllib
from dataclasses import asdict, dataclass
from importlib import resources
from pathlib import Path
from typing import Any

from copycut_eval import cutout_compare, signature_compare
from copycut_eval.cuts import score_cuts

REFERENCE = Path(__file__).resolve().parents[2] / "templates/videos/template.mp4"
MATTE_NAME = "cutout_mattes.mkv"  # written by the analyzer next to its template
EMBEDDINGS_NAME = "embeddings.npz"  # refFrames vectors, written next to the template


@dataclass(frozen=True, slots=True)
class TemplateScore:
    cuts_true: int
    cuts_found: int
    cut_recall: float  # share of true cuts found within ±1 frame
    false_cut_rate: float
    text_true: int
    text_exact: float  # share of the key's texts found with the same characters
    text_position_error: float  # mean centre distance of matched texts, in frame heights
    text_timing_error_ms: int  # worst |start| or |end| difference over matched texts
    text_size_error: float  # mean relative sizeRel difference of matched texts (diagnostic)
    font_match: float  # share of matched texts whose fontFamily equals the key's
    transitions_true: int
    transition_accuracy: float  # share of key boundaries with the same transition type
    false_soft_transitions: int  # fades/dips reported where the key has a hard cut
    beats_true: int
    beats_matched: int
    beat_alignment_ms: float  # median |auto - key| over one-to-one matched beats
    start_beats_true: int
    start_beat_recall: float  # share of the key's clip startBeats reproduced (same clip, same beat)
    start_beats_extra: int  # auto startBeats on clips where the key has none (diagnostic)
    masks_true: int
    masks_found: int


def _frame(ms: int, fps: float) -> int:
    return int((2 * ms * round(fps) + 1000) // 2000)


def _clips(template: dict[str, Any]) -> list[dict[str, Any]]:
    return [la for la in template["layers"] if la["type"] == "video_region" and "cutout" not in la]


def match_beats(key_ms: list[int], auto_ms: list[int]) -> list[tuple[int, int]]:
    """One-to-one (key, auto) beat pairs, closest first, each within half a key beat period."""
    if len(key_ms) < 2 or not auto_ms:
        return []
    reach = statistics.median(b - a for a, b in itertools.pairwise(key_ms)) / 2
    pairs = sorted((abs(a - k), k, a) for k in key_ms for a in auto_ms if abs(a - k) < reach)
    used_k: set[int] = set()
    used_a: set[int] = set()
    out = []
    for _, k, a in pairs:
        if k not in used_k and a not in used_a:
            used_k.add(k)
            used_a.add(a)
            out.append((k, a))
    return sorted(out)


def _start_beat_scores(
    key: dict[str, Any], auto: dict[str, Any], beats: list[tuple[int, int]], fps: float
) -> tuple[int, float, int]:
    """(key clips with startBeat, share reproduced, extra auto startBeats).

    Beat lists differ between templates, so indices are compared through beat times: an auto
    clip starting within ±1 frame of the key clip must point at the auto beat paired with the
    key's beat.
    """
    key_beats, auto_beats = key["music"].get("beatsMs", []), auto["music"].get("beatsMs", [])
    paired = set(beats)
    auto_by_frame = {_frame(a["startMs"], fps): a for a in _clips(auto)}
    truth = [k for k in _clips(key) if "startBeat" in k]
    hit = 0
    for k in truth:
        frame = _frame(k["startMs"], fps)
        answer = next(
            (auto_by_frame[f] for f in (frame, frame - 1, frame + 1) if f in auto_by_frame), None
        )
        if answer is not None and answer.get("startBeat", len(auto_beats)) < len(auto_beats):
            pair = (key_beats[k["startBeat"]], auto_beats[answer["startBeat"]])
            hit += pair in paired
    key_frames = {_frame(k["startMs"], fps) for k in truth}
    extra = sum(
        1
        for a in _clips(auto)
        if "startBeat" in a and not {_frame(a["startMs"], fps) + d for d in (-1, 0, 1)} & key_frames
    )
    recall = hit / len(truth) if truth else 1.0
    return len(truth), round(recall, 4), extra


def _transition_scores(
    key: dict[str, Any], auto: dict[str, Any], fps: float
) -> tuple[int, float, int]:
    """(key boundaries, type accuracy, false soft transitions).

    A boundary is a clip start after time 0. An auto clip answers it when it starts within
    ±1 frame or, for a fade (which starts early), when the fade covers the key's cut.
    """

    def kind(layer: dict[str, Any]) -> str:
        # 1.1 (ADR 0003): an incoming fade is a fade_in preset from the clip's start; a dip
        # renders the same ramp (only the clip timing differs), so both count as "fade"
        if any(u["name"] == "fade_in" and u["fromMs"] == 0 for u in layer.get("presets", [])):
            return "fade"
        t = str(layer.get("transitionIn", {}).get("type", "cut"))
        return "fade" if t == "dip_to_black" else t

    def fade_ms(layer: dict[str, Any]) -> int:
        use = next((u for u in layer.get("presets", []) if u["name"] == "fade_in"), None)
        return int(use["toMs"]) if use else int(layer["transitionIn"].get("durationMs", 0))

    auto_clips = [la for la in _clips(auto) if la["startMs"] > 0]
    truth = [la for la in _clips(key) if la["startMs"] > 0]
    right = false_soft = 0
    for k in truth:
        frame = _frame(k["startMs"], fps)
        same = [a for a in auto_clips if abs(_frame(a["startMs"], fps) - frame) <= 1]
        covering = [
            a
            for a in auto_clips
            if kind(a) == "fade"
            and _frame(a["startMs"], fps) <= frame <= _frame(a["startMs"] + fade_ms(a), fps)
        ]
        answer = next(iter(same or covering), None)
        if answer is not None:
            right += kind(answer) == kind(k)
            false_soft += kind(k) == "cut" and kind(answer) != "cut"
    accuracy = right / len(truth) if truth else 1.0
    return len(truth), round(accuracy, 4), false_soft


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
    timing = [
        max(abs(k["startMs"] - a["startMs"]), abs(k["endMs"] - a["endMs"])) for k, a in matched
    ]
    sizes = [
        abs(a["style"]["sizeRel"] - k["style"]["sizeRel"]) / k["style"]["sizeRel"]
        for k, a in matched
    ]
    fonts = [k["style"]["fontFamily"] == a["style"]["fontFamily"] for k, a in matched]
    transitions_true, transition_accuracy, false_soft = _transition_scores(key, auto, fps)
    beats = match_beats(key["music"].get("beatsMs", []), auto["music"].get("beatsMs", []))
    start_beats_true, start_beat_recall, start_beats_extra = _start_beat_scores(
        key, auto, beats, fps
    )
    return TemplateScore(
        cuts_true=cuts.n_true,
        cuts_found=cuts.n_pred,
        cut_recall=round(cuts.recall_within_tol, 4),
        false_cut_rate=round(cuts.false_cut_rate, 4),
        text_true=len(key_texts),
        text_exact=round(len(matched) / len(key_texts), 4) if key_texts else 1.0,
        text_position_error=round(sum(errors) / len(errors), 4) if errors else 0.0,
        text_timing_error_ms=max(timing, default=0),
        text_size_error=round(sum(sizes) / len(sizes), 4) if sizes else 0.0,
        font_match=round(sum(fonts) / len(fonts), 4) if fonts else 1.0,
        transitions_true=transitions_true,
        transition_accuracy=transition_accuracy,
        false_soft_transitions=false_soft,
        beats_true=len(key["music"].get("beatsMs", [])),
        beats_matched=len(beats),
        # no matched beat at all is as bad as it gets
        beat_alignment_ms=(
            float(statistics.median(abs(a - k) for k, a in beats)) if beats else float("inf")
        ),
        start_beats_true=start_beats_true,
        start_beat_recall=start_beat_recall,
        start_beats_extra=start_beats_extra,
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
    if score.text_timing_error_ms > thresholds["text_timing_error_ms_max"]:
        out.append(
            f"text timing error {score.text_timing_error_ms} ms > "
            f"{thresholds['text_timing_error_ms_max']}"
        )
    if score.font_match < thresholds["font_match_min"]:
        out.append(f"font match {score.font_match} < {thresholds['font_match_min']}")
    if score.transition_accuracy < thresholds["transition_accuracy_min"]:
        out.append(
            f"transition accuracy {score.transition_accuracy} < "
            f"{thresholds['transition_accuracy_min']}"
        )
    if score.false_soft_transitions > thresholds["false_soft_transitions_max"]:
        out.append(
            f"false soft transitions {score.false_soft_transitions} > "
            f"{thresholds['false_soft_transitions_max']}"
        )
    if score.beat_alignment_ms > thresholds["beat_alignment_ms_max"]:
        out.append(
            f"beat alignment {score.beat_alignment_ms} ms > {thresholds['beat_alignment_ms_max']}"
        )
    if score.start_beat_recall < thresholds["start_beat_recall_min"]:
        out.append(
            f"startBeat recall {score.start_beat_recall} < {thresholds['start_beat_recall_min']}"
        )
    return out


def load_thresholds(path: Path | None = None) -> dict[str, float]:
    if path is None:
        ref = resources.files("copycut_eval").joinpath("thresholds.toml")
        text = ref.read_text("utf-8")
    else:
        text = path.read_text("utf-8")
    values: dict[str, float] = tomllib.loads(text)["analyzer"]
    return values


def _cutout_problems(
    key: dict[str, Any], auto: dict[str, Any], auto_dir: Path, reference: Path,
    thresholds: dict[str, float],
) -> list[str]:  # fmt: skip
    """Cut-out layers (cutout_compare.py); mask IoU when the analyzer wrote its SAM matte and
    the reference video is present."""
    cut = cutout_compare.score_cutouts(key, auto)
    for name, value in asdict(cut).items():
        print(f"{name:22} {value}")
    matte = auto_dir / MATTE_NAME
    iou = None
    if matte.is_file() and reference.is_file():
        iou = cutout_compare.matte_iou(key, reference, matte)
        print(f"{'cutout_mask_iou':22} {iou}")
    else:
        print(f"{'cutout_mask_iou':22} skipped (no matte or no reference video)")
    return cutout_compare.cutout_failures(cut, iou, thresholds)


def _signature_problems(
    key: dict[str, Any], auto: dict[str, Any], auto_dir: Path, thresholds: dict[str, float]
) -> list[str]:
    """Slot signatures and the refFrames embedding sanity (signature_compare.py). Missing
    embeddings score 0, so they fail rather than pass silently."""
    path = auto_dir / EMBEDDINGS_NAME
    vectors = signature_compare.read_npz(path) if path.is_file() else {}
    score = signature_compare.score_signatures(key, auto, vectors)
    for name, value in asdict(score).items():
        print(f"{name:22} {value}")
    return signature_compare.signature_failures(score, thresholds)


def main() -> None:
    ap = argparse.ArgumentParser(description="Score an analysed template against its answer key.")
    ap.add_argument("--key", type=Path, required=True)
    ap.add_argument("--auto", type=Path, required=True)
    ap.add_argument("--thresholds", type=Path, default=None)
    ap.add_argument("--reference", type=Path, default=REFERENCE, help="video for the mask IoU")
    args = ap.parse_args()
    key, auto = json.loads(args.key.read_text("utf-8")), json.loads(args.auto.read_text("utf-8"))
    score = compare(key, auto)
    for name, value in asdict(score).items():
        print(f"{name:22} {value}")
    problems = failures(score, load_thresholds(args.thresholds))
    problems += _cutout_problems(
        key, auto, args.auto.parent, args.reference, load_thresholds(args.thresholds)
    )
    problems += _signature_problems(key, auto, args.auto.parent, load_thresholds(args.thresholds))
    if problems:
        raise SystemExit("BELOW THRESHOLD: " + "; ".join(problems))
    print("all analyzer metrics meet their thresholds")


if __name__ == "__main__":
    main()
