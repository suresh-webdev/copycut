"""Schema + semantic validation tests. The continuity rule (CLAUDE.md §2.3) is a hard invariant."""

from __future__ import annotations

import copy
import json
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from aurashot_schema import ProjectValidationError, check_project, validate_project

REPO = Path(__file__).resolve().parents[4]
SCHEMA_SRC = REPO / "packages/schema/project.schema.json"
SCHEMA_PKG = REPO / "packages/schema/python/src/aurashot_schema/project.schema.json"
TEMPLATES = sorted((REPO / "templates").glob("*.json"))


def _load(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text())
    return data


@pytest.fixture
def template() -> dict[str, Any]:
    return _load(REPO / "templates/himachal_v1.json")


def _fill(template: dict[str, Any]) -> dict[str, Any]:
    """Turn the template into a project whose every slot uses a valid continuous interval."""
    proj = copy.deepcopy(template)
    proj["kind"] = "project"
    proj["id"] = "proj_test"
    proj["assets"] = [{"id": "asset_1", "kind": "video", "durationMs": 120_000, "fps": 30}]
    cursor = 0
    for layer in proj["layers"]:
        if layer["type"] != "video_region":
            continue
        length = layer["endMs"] - layer["startMs"]
        layer["slot"]["source"] = {"assetId": "asset_1", "inMs": cursor, "outMs": cursor + length}
        cursor += length
    return proj


def _codes(doc: dict[str, Any]) -> set[str]:
    return {i.code for i in check_project(doc)}


def _first_region(doc: dict[str, Any]) -> dict[str, Any]:
    region: dict[str, Any] = next(la for la in doc["layers"] if la["type"] == "video_region")
    return region


def test_packaged_schema_matches_source() -> None:
    assert SCHEMA_PKG.read_text() == SCHEMA_SRC.read_text(), "run `make schema`"


@pytest.mark.parametrize("path", TEMPLATES, ids=lambda p: p.name)
def test_all_templates_valid(path: Path) -> None:
    doc = _load(path)
    assert doc["kind"] == "template"
    validate_project(doc)


def test_filled_project_valid(template: dict[str, Any]) -> None:
    project = validate_project(_fill(template))
    assert project.kind == "project"


def test_template_must_not_have_sources(template: dict[str, Any]) -> None:
    doc = _fill(template)
    doc["kind"] = "template"
    assert "TEMPLATE_HAS_SOURCE" in _codes(doc)


class TestContinuity:
    def test_source_cannot_reference_two_assets(self, template: dict[str, Any]) -> None:
        doc = _fill(template)
        _first_region(doc)["slot"]["source"]["assetIds"] = ["asset_1", "asset_2"]
        assert "SCHEMA" in _codes(doc)

    def test_source_must_be_object_not_list_of_segments(self, template: dict[str, Any]) -> None:
        doc = _fill(template)
        src = _first_region(doc)["slot"]["source"]
        _first_region(doc)["slot"]["source"] = [src, src]
        assert "SCHEMA" in _codes(doc)

    def test_out_before_in(self, template: dict[str, Any]) -> None:
        doc = _fill(template)
        src = _first_region(doc)["slot"]["source"]
        src["inMs"], src["outMs"] = src["outMs"], src["inMs"]
        assert "CONTINUITY" in _codes(doc)

    def test_interval_length_must_match_slot(self, template: dict[str, Any]) -> None:
        doc = _fill(template)
        _first_region(doc)["slot"]["source"]["outMs"] += 500
        assert "CONTINUITY" in _codes(doc)

    def test_one_frame_rounding_tolerated(self, template: dict[str, Any]) -> None:
        doc = _fill(template)
        _first_region(doc)["slot"]["source"]["outMs"] += 20  # < 33ms at 30fps
        assert check_project(doc) == []

    def test_interval_past_asset_end(self, template: dict[str, Any]) -> None:
        doc = _fill(template)
        doc["assets"][0]["durationMs"] = 1000
        assert "CONTINUITY" in _codes(doc)

    def test_unknown_asset(self, template: dict[str, Any]) -> None:
        doc = _fill(template)
        _first_region(doc)["slot"]["source"]["assetId"] = "nope"
        assert "UNKNOWN_ASSET" in _codes(doc)

    def test_audio_asset_cannot_fill_video_slot(self, template: dict[str, Any]) -> None:
        doc = _fill(template)
        doc["assets"][0]["kind"] = "audio"
        assert "ASSET_KIND" in _codes(doc)


def test_layer_beyond_duration(template: dict[str, Any]) -> None:
    template["layers"][0]["endMs"] = 999_999
    assert "LAYER_TIME" in _codes(template)


def test_duplicate_layer_ids(template: dict[str, Any]) -> None:
    template["layers"][1]["id"] = template["layers"][0]["id"]
    assert "DUPLICATE_ID" in _codes(template)


def _masked_region(doc: dict[str, Any]) -> dict[str, Any]:
    region: dict[str, Any] = next(la for la in doc["layers"] if "mask" in la)
    return region


def test_keyframes_must_increase(template: dict[str, Any]) -> None:
    region = _first_region(template)
    first = region["geometry"]["keyframes"][0]
    region["geometry"]["keyframes"] = [{**first, "tMs": 100}, {**first, "tMs": 0}]
    assert "KEYFRAME_ORDER" in _codes(template)


class TestMask:
    def test_mask_keyframes_must_increase(self, template: dict[str, Any]) -> None:
        _masked_region(template)["mask"]["keyframes"].reverse()
        issues = [i for i in check_project(template) if i.code == "KEYFRAME_ORDER"]
        assert issues and issues[0].path.endswith("/mask")

    def test_mask_keyframe_beyond_layer_end(self, template: dict[str, Any]) -> None:
        region = _masked_region(template)
        region["mask"]["keyframes"][-1]["tMs"] = region["endMs"] - region["startMs"] + 1
        assert "KEYFRAME_ORDER" in _codes(template)

    def test_mask_needs_a_keyframe(self, template: dict[str, Any]) -> None:
        _masked_region(template)["mask"]["keyframes"] = []
        assert "SCHEMA" in _codes(template)


def test_slots_never_overlap_within_a_track(template: dict[str, Any]) -> None:
    """Answer-key sanity: full-band clips play back to back, with no gap or overlap."""
    full = [
        la
        for la in template["layers"]
        if la["type"] == "video_region" and la["id"].startswith(("mont_", "feat_"))
    ]
    assert len(full) > 1
    for a, b in pairwise(full):
        assert a["endMs"] == b["startMs"], (a["id"], b["id"])
    assert full[-1]["endMs"] == template["meta"]["durationMs"]


def test_validate_raises(template: dict[str, Any]) -> None:
    template["layers"][0]["endMs"] = 0
    with pytest.raises(ProjectValidationError):
        validate_project(template)
