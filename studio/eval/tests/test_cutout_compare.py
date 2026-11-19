from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from copycut_eval import cutout_compare as cc
from copycut_eval import reference_plates as plates
from copycut_eval.reconstruction import range_ssim
from copycut_eval.template_compare import load_thresholds

REPO = Path(__file__).resolve().parents[3]


@pytest.fixture
def key() -> dict[str, Any]:
    data: dict[str, Any] = json.loads((REPO / "templates/himachal_v1.json").read_text())
    return data


def _layer(t: dict[str, Any], layer_id: str) -> dict[str, Any]:
    return next(la for la in t["layers"] if la["id"] == layer_id)


def test_the_key_scores_perfectly_against_itself(key: dict[str, Any]) -> None:
    s = cc.score_cutouts(key, key)
    assert (s.cutouts_true, s.cutouts_found, s.cutout_recall, s.cutout_precision) == (5, 5, 1, 1)
    assert (s.cutout_start_error, s.cutout_end_error) == (0, 0)
    assert s.continues_accuracy == s.silhouette_accuracy == s.cutout_subject_accuracy == 1.0
    assert cc.cutout_failures(s, 1.0, load_thresholds()) == []


def test_missing_shifted_and_wrongly_linked_cut_outs_are_caught(key: dict[str, Any]) -> None:
    auto = copy.deepcopy(key)
    auto["layers"] = [la for la in auto["layers"] if la["id"] != "feat_10_pre"]
    _layer(auto, "fg_cut")["startMs"] += 200  # 6 frames late
    _layer(auto, "fg_cut")["cutout"]["continues"] = "shot_66"  # wrong: the key has no link
    _layer(auto, "hero_flash").pop("presets")  # the silhouette preset missed (ADR 0003)
    s = cc.score_cutouts(key, auto)
    assert (s.cutout_recall, s.cutout_precision, s.cutout_start_error) == (0.8, 1.0, 6)
    assert s.continues_accuracy == 0.75 and s.silhouette_accuracy == 0.75
    problems = cc.cutout_failures(s, -1.0, load_thresholds())
    names = [p.rsplit(" ", 3)[0] for p in problems]
    assert names == [
        "cut-out start error", "continues accuracy", "silhouette accuracy", "cut-out mask IoU"
    ]  # fmt: skip


def test_links_compare_the_clip_not_the_slot_name(key: dict[str, Any]) -> None:
    auto = copy.deepcopy(key)
    for la in auto["layers"]:  # renumber every slot: links still point at the same clips
        if la["type"] == "video_region":
            la["slot"]["slotId"] = "x_" + la["slot"]["slotId"]
            if "continues" in la.get("cutout", {}):
                la["cutout"]["continues"] = "x_" + la["cutout"]["continues"]
    assert cc.score_cutouts(key, auto).continues_accuracy == 1.0


def test_pairs_are_one_to_one_by_overlap() -> None:
    def layer(start: int, end: int) -> dict[str, Any]:
        return {"startMs": start, "endMs": end}

    key = [layer(0, 1000), layer(1000, 2000)]
    auto = [layer(900, 2000), layer(0, 300)]
    pairs = cc.match_cutouts(key, auto, 30)
    assert [(k["startMs"], a["startMs"]) for k, a in pairs] == [(1000, 900), (0, 0)]


def test_mask_iou() -> None:
    a, b = bytes([255, 255, 0, 0]), bytes([255, 0, 255, 0])
    assert cc.mask_iou([a, a], [a, b]) == round((1 + 1 / 3) / 2, 4)
    assert cc.mask_iou([bytes(4)], [bytes(4)]) == 1.0


def test_key_frames_are_the_roadmap_ranges(key: dict[str, Any]) -> None:
    frames = cc.key_frames(key)
    assert frames[0] == 5 and 45 in frames and 46 not in frames
    assert len(frames) == 41 + 32 + 15 + 7


def test_range_ssim_and_matte_graph() -> None:
    log = "\n".join(
        f"n:{n} Y:0.9 U:0.9 V:0.9 All:{0.5 if n == 3 else 0.9} (10)" for n in range(1, 6)
    )
    assert range_ssim(log, [(2, 3)]) == 0.5 and range_ssim(log, [(0, 2)]) == 0.9
    assert range_ssim(log, [(10, 12)]) is None
    graph = plates.matte_graph([(5, 46)])
    assert "alphamerge" in graph and "between(n,5,45)" in graph
