from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from copycut_eval.template_compare import compare, failures, load_thresholds

REPO = Path(__file__).resolve().parents[3]


@pytest.fixture
def key() -> dict[str, Any]:
    data: dict[str, Any] = json.loads((REPO / "templates/himachal_v1.json").read_text())
    return data


def test_a_template_scores_perfectly_against_itself(key: dict[str, Any]) -> None:
    score = compare(key, key)
    assert (score.cut_recall, score.false_cut_rate, score.text_exact) == (1.0, 0.0, 1.0)
    assert score.cuts_true == 76 and score.text_true == 4  # cut-out layers are not counted
    assert score.text_position_error == 0.0 and score.masks_true == score.masks_found
    assert failures(score, load_thresholds()) == []


def test_missing_cuts_wrong_text_and_extra_cuts_are_caught(key: dict[str, Any]) -> None:
    auto = copy.deepcopy(key)
    clips = [la for la in auto["layers"] if la["type"] == "video_region" and "cutout" not in la]
    for layer in clips[:10]:
        auto["layers"].remove(layer)  # ten cuts never found
    next(la for la in auto["layers"] if la["type"] == "text")["text"] = "H1MACHAL"
    score = compare(key, auto)
    assert score.cut_recall == pytest.approx(66 / 76, abs=1e-3)
    assert score.text_exact == 0.75
    problems = failures(score, load_thresholds())
    assert any("cut recall" in p for p in problems) and any("text exact" in p for p in problems)


def test_cuts_one_frame_off_still_count(key: dict[str, Any]) -> None:
    auto = copy.deepcopy(key)
    for layer in auto["layers"]:
        if layer["type"] == "video_region" and layer["startMs"] > 0:
            layer["startMs"] += 33  # one frame late
    assert compare(key, auto).cut_recall == 1.0


def test_new_metrics_are_perfect_against_itself(key: dict[str, Any]) -> None:
    score = compare(key, key)
    assert score.beat_alignment_ms == 0 and score.beats_matched == score.beats_true == 42
    assert score.text_timing_error_ms == 0 and score.font_match == 1.0
    assert score.transition_accuracy == 1.0 and score.false_soft_transitions == 0
    assert score.transitions_true == 75  # every clip start after 0, cut-outs excluded


def test_late_beats_wrong_text_timing_and_a_false_fade_are_caught(key: dict[str, Any]) -> None:
    auto = copy.deepcopy(key)
    auto["music"]["beatsMs"] = [b + 120 for b in key["music"]["beatsMs"]]
    text = next(la for la in auto["layers"] if la["type"] == "text")
    text["endMs"] -= 200
    text["style"]["fontFamily"] = "Inter"
    clip = next(la for la in auto["layers"] if la["type"] == "video_region" and la["startMs"] > 0)
    clip["presets"] = [{"name": "fade_in", "fromMs": 0, "toMs": 200}]  # ADR 0003
    score = compare(key, auto)
    assert score.beat_alignment_ms == 120
    assert score.text_timing_error_ms == 200 and score.font_match == 0.75
    assert score.false_soft_transitions == 1 and score.transition_accuracy < 1.0
    problems = " ".join(failures(score, load_thresholds()))
    for name in ("beat alignment", "text timing", "font match", "false soft"):
        assert name in problems


def test_no_beats_at_all_fails_beat_alignment(key: dict[str, Any]) -> None:
    auto = copy.deepcopy(key)
    auto["music"]["beatsMs"] = []
    assert any("beat alignment" in p for p in failures(compare(key, auto), load_thresholds()))


def test_start_beats_compare_by_beat_time_not_index(key: dict[str, Any]) -> None:
    score = compare(key, key)
    assert score.start_beats_true == 11 and score.start_beat_recall == 1.0
    assert score.start_beats_extra == 0
    auto = copy.deepcopy(key)
    # an extra early beat shifts every index by one; the same beats must still count
    auto["music"]["beatsMs"] = [100, *key["music"]["beatsMs"]]
    for layer in auto["layers"]:
        if "startBeat" in layer:
            layer["startBeat"] += 1
    assert compare(key, auto).start_beat_recall == 1.0


def test_missing_wrong_and_extra_start_beats_are_caught(key: dict[str, Any]) -> None:
    auto = copy.deepcopy(key)
    with_beat = [la for la in auto["layers"] if "startBeat" in la]
    for layer in with_beat[:3]:
        del layer["startBeat"]
    with_beat[3]["startBeat"] += 1  # the neighbouring beat
    clips = [la for la in auto["layers"] if la["type"] == "video_region" and "cutout" not in la]
    next(la for la in clips if "startBeat" not in la and la["startMs"] > 0)["startBeat"] = 0
    score = compare(key, auto)
    assert score.start_beat_recall == pytest.approx(7 / 11, abs=1e-3)
    assert score.start_beats_extra == 1
    assert any("startBeat recall" in p for p in failures(score, load_thresholds()))
