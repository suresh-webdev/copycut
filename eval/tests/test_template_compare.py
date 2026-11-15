from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from aurashot_eval.template_compare import compare, failures, load_thresholds

REPO = Path(__file__).resolve().parents[2]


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
