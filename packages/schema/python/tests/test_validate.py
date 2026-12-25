"""Schema + semantic validation tests. The continuity rule (CLAUDE.md §2.3) is a hard invariant."""

from __future__ import annotations

import copy
import json
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from copycut_schema import ProjectValidationError, check_project, validate_project

REPO = Path(__file__).resolve().parents[4]
SCHEMA_SRC = REPO / "packages/schema/project.schema.json"
SCHEMA_PKG = REPO / "packages/schema/python/src/copycut_schema/project.schema.json"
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
    # cut-out layers read a matted (alpha) copy of the same footage
    proj["assets"].append(
        {
            "id": "asset_1_cut",
            "kind": "video",
            "durationMs": 120_000,
            "fps": 30,
            "alpha": True,
            "derivedFrom": {"assetId": "asset_1", "offsetMs": 0},
        }
    )
    regions = [la for la in proj["layers"] if la["type"] == "video_region"]
    cursor = 0
    for layer in regions:
        if "cutout" in layer:
            continue
        length = layer["endMs"] - layer["startMs"]
        layer["slot"]["source"] = {"assetId": "asset_1", "inMs": cursor, "outMs": cursor + length}
        cursor += length
    by_slot = {la["slot"]["slotId"]: la for la in regions}
    for layer in regions:
        if "cutout" not in layer:
            continue
        length = layer["endMs"] - layer["startMs"]
        linked = by_slot.get(layer["cutout"].get("continues", ""))
        # linked cut-outs show the same moment of the same footage as their slot
        start = 0
        if linked:
            start = linked["slot"]["source"]["inMs"] + layer["startMs"] - linked["startMs"]
        layer["slot"]["source"] = {
            "assetId": "asset_1_cut",
            "inMs": start,
            "outMs": start + length,
        }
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


def test_music_offset_must_be_inside_the_song(template: dict[str, Any]) -> None:
    template["assets"] = [{"id": "song", "kind": "audio", "durationMs": 30_000, "uri": "s.m4a"}]
    template["music"]["assetId"] = "song"
    template["music"]["offsetMs"] = 29_999
    assert "MUSIC_OFFSET" not in _codes(template)
    template["music"]["offsetMs"] = 30_000
    assert "MUSIC_OFFSET" in _codes(template)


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
        if la["type"] == "video_region"
        and la["id"].startswith(("mont_", "feat_"))
        and "cutout" not in la
    ]
    assert len(full) > 1
    for a, b in pairwise(full):
        assert a["endMs"] == b["startMs"], (a["id"], b["id"])
    assert full[-1]["endMs"] == template["meta"]["durationMs"]


def test_validate_raises(template: dict[str, Any]) -> None:
    template["layers"][0]["endMs"] = 0
    with pytest.raises(ProjectValidationError):
        validate_project(template)


def test_time_map_keeps_one_source_interval(template: dict[str, Any]) -> None:
    doc = _fill(template)
    layer = _first_region(doc)
    doc["layers"] = [layer]
    layer["timeMap"] = [{"tMs": 0, "v": 0, "ease": "hold"}, {"tMs": 200, "v": 0.8}]
    assert not check_project(doc)
    layer["slot"]["source"]["outMs"] += 200
    assert "CONTINUITY" in _codes(doc)


@pytest.mark.parametrize(
    ("keys", "code"),
    [
        ([(1, 0), (200, 1)], "TRACK_ORDER"),
        ([(0, 0), (0, 1)], "TRACK_ORDER"),
        ([(0, 0), (120_000, 1)], "TRACK_ORDER"),
        ([(0, 0), (200, 1.1)], "TRACK_RANGE"),
        ([(0, 1), (200, 0.7)], "TRACK_RANGE"),
    ],
)
def test_bad_time_map(template: dict[str, Any], keys: list[tuple[int, float]], code: str) -> None:
    _first_region(template)["timeMap"] = [{"tMs": t, "v": v} for t, v in keys]
    assert code in _codes(template)


def test_same_clip_link_names_the_first_shot_of_its_group(template: dict[str, Any]) -> None:
    plain = [la for la in template["layers"] if la["type"] == "video_region" and "cutout" not in la]
    first, second, third = (la["slot"] for la in plain[:3])
    second["sameClipAs"] = third["sameClipAs"] = first["slotId"]
    assert "SAME_CLIP_LINK" not in _codes(template)
    third["sameClipAs"] = second["slotId"]  # a chain: must name the first shot
    assert "SAME_CLIP_LINK" in _codes(template)
    third["sameClipAs"] = third["slotId"]
    assert "SAME_CLIP_LINK" in _codes(template)
    third["sameClipAs"] = "shot_nope"
    assert "SAME_CLIP_LINK" in _codes(template)


class TestCutout:
    @staticmethod
    def _linked(doc: dict[str, Any]) -> dict[str, Any]:
        layer: dict[str, Any] = next(
            la for la in doc["layers"] if "continues" in la.get("cutout", {})
        )
        return layer

    def test_cutout_needs_alpha_asset(self, template: dict[str, Any]) -> None:
        doc = _fill(template)
        self._linked(doc)["slot"]["source"]["assetId"] = "asset_1"
        assert "CUTOUT_ALPHA" in _codes(doc)

    def test_cutout_must_link_to_a_real_slot(self, template: dict[str, Any]) -> None:
        self._linked(template)["cutout"]["continues"] = "shot_nope"
        assert "CUTOUT_LINK" in _codes(template)

    def test_linked_cutout_uses_the_same_source_clock(self, template: dict[str, Any]) -> None:
        self._linked(template)["timeMap"] = [{"tMs": 0, "v": 0}, {"tMs": 1, "v": 1}]
        assert "CUTOUT_LINK" in _codes(template)

    def test_linked_cutout_can_hold_its_first_source_frame(self, template: dict[str, Any]) -> None:
        doc = _fill(template)
        self._linked(doc)["timeMap"] = [{"tMs": 0, "v": 0}, {"tMs": 1, "v": 0}]
        validate_project(doc)

    def test_linked_cutout_must_be_the_same_moment(self, template: dict[str, Any]) -> None:
        doc = _fill(template)
        src = self._linked(doc)["slot"]["source"]
        src["inMs"] += 2000
        src["outMs"] += 2000
        assert "CUTOUT_CONTINUITY" in _codes(doc)

    def test_linked_cutout_must_come_from_the_same_footage(self, template: dict[str, Any]) -> None:
        doc = _fill(template)
        doc["assets"].append({"id": "asset_2", "kind": "video", "durationMs": 120_000})
        doc["assets"][1]["derivedFrom"] = {"assetId": "asset_2", "offsetMs": 0}
        assert "CUTOUT_CONTINUITY" in _codes(doc)

    def test_unknown_parent_asset(self, template: dict[str, Any]) -> None:
        doc = _fill(template)
        doc["assets"][1]["derivedFrom"] = {"assetId": "nope"}
        assert "UNKNOWN_ASSET" in _codes(doc)

    @staticmethod
    def _with_matte_frames(template: dict[str, Any]) -> dict[str, Any]:
        doc = _fill(template)
        doc["assets"][1]["matteFrames"] = {"count": 3600, "fps": 30}
        doc["assets"][1]["uri"] = "mattes/asset_1_cut"
        return doc

    def test_matte_frames_asset_is_valid(self, template: dict[str, Any]) -> None:
        validate_project(self._with_matte_frames(template))

    def test_matte_frames_need_the_clip_they_colour_from(self, template: dict[str, Any]) -> None:
        doc = self._with_matte_frames(template)
        del doc["assets"][1]["derivedFrom"]
        assert "MATTE_FRAMES" in _codes(doc)

    def test_matte_frames_need_alpha(self, template: dict[str, Any]) -> None:
        doc = self._with_matte_frames(template)
        doc["assets"][1]["alpha"] = False
        assert "MATTE_FRAMES" in _codes(doc)

    def test_matte_frames_cannot_colour_from_another_matte(self, template: dict[str, Any]) -> None:
        doc = self._with_matte_frames(template)
        doc["assets"].append({**doc["assets"][1], "id": "asset_1_cut2"})
        doc["assets"][2]["derivedFrom"] = {"assetId": "asset_1_cut"}
        assert "MATTE_FRAMES" in _codes(doc)

    def test_matte_frames_cover_the_asset(self, template: dict[str, Any]) -> None:
        doc = self._with_matte_frames(template)
        doc["assets"][1]["matteFrames"]["count"] = 3598
        assert "MATTE_FRAMES" in _codes(doc)

    @pytest.mark.parametrize("frames", [{"count": 0, "fps": 30}, {"count": 9, "fps": 0}])
    def test_matte_frames_numbers_are_sane(
        self, template: dict[str, Any], frames: dict[str, Any]
    ) -> None:
        doc = self._with_matte_frames(template)
        doc["assets"][1]["matteFrames"] = frames
        assert "SCHEMA" in _codes(doc)


_GOOD_CORRECT: dict[str, Any] = {
    "gains": [0.98, 1.0, 1.02],
    "scale": 1.1,
    "offset": -0.02,
    "gamma": 0.95,
}


class TestColorCorrect:
    def test_valid_first_effect(self, template: dict[str, Any]) -> None:
        doc = _fill(template)
        _first_region(doc)["effects"] = [
            {"type": "color_correct", "params": dict(_GOOD_CORRECT)},
            {"type": "color_grade", "params": {"look": "cinematic", "strength": 0.5}},
        ]
        assert "COLOR_CORRECT" not in _codes(doc)

    @pytest.mark.parametrize(
        "params",
        [
            {**_GOOD_CORRECT, "gamma": 3.0},
            {**_GOOD_CORRECT, "gains": [1.0, 1.0]},
            {**_GOOD_CORRECT, "offset": "0"},
            {"gains": [1, 1, 1], "scale": 1, "offset": 0},
            {**_GOOD_CORRECT, "lut": "x.cube"},
        ],
    )
    def test_bad_params(self, template: dict[str, Any], params: dict[str, Any]) -> None:
        doc = _fill(template)
        _first_region(doc)["effects"] = [{"type": "color_correct", "params": params}]
        assert "COLOR_CORRECT" in _codes(doc)

    def test_must_come_first(self, template: dict[str, Any]) -> None:
        doc = _fill(template)
        _first_region(doc)["effects"] = [
            {"type": "color_grade", "params": {"look": "cinematic", "strength": 0.5}},
            {"type": "color_correct", "params": dict(_GOOD_CORRECT)},
        ]
        assert "COLOR_CORRECT" in _codes(doc)


_AUTO_LOOK: dict[str, Any] = {
    "look": "night",
    "strength": 0.8,
    "curves": {"r": [0.0, 0.5, 1.0], "g": [0.0, 0.5, 1.0], "b": [0.02, 0.5, 0.98]},
    "saturation": 0.95,
    "skinProtect": 0.6,
}


class TestAutoLook:
    def test_valid(self, template: dict[str, Any]) -> None:
        doc = _fill(template)
        _first_region(doc)["effects"] = [{"type": "color_grade", "params": dict(_AUTO_LOOK)}]
        assert "COLOR_GRADE" not in _codes(doc)

    @pytest.mark.parametrize(
        "params",
        [
            {**_AUTO_LOOK, "saturation": 3},
            {**_AUTO_LOOK, "strength": 2},
            {**_AUTO_LOOK, "curves": {"r": [0, 1], "g": [0, 1]}},
            {**_AUTO_LOOK, "curves": {"r": [0, 1.5], "g": [0, 1], "b": [0, 1]}},
            {**_AUTO_LOOK, "extra": 1},
            {k: v for k, v in _AUTO_LOOK.items() if k != "skinProtect"},
        ],
    )
    def test_invalid(self, template: dict[str, Any], params: dict[str, Any]) -> None:
        doc = _fill(template)
        _first_region(doc)["effects"] = [{"type": "color_grade", "params": params}]
        assert "COLOR_GRADE" in _codes(doc)


def _first_clip(doc: dict[str, Any]) -> dict[str, Any]:
    clip: dict[str, Any] = next(la for la in doc["layers"] if la["type"] == "video_region")
    return clip


def _codes(doc: dict[str, Any]) -> set[str]:
    return {i.code for i in check_project(doc)}


def test_1_0_transitions_and_effects_are_gone(template: dict[str, Any]) -> None:
    """ADR 0003: edits are presets; projects become 1.1 through copycut_schema.migrate."""
    clip = _first_clip(template)
    clip["transitionIn"] = {"type": "fade", "durationMs": 300}
    assert "SCHEMA" in _codes(template)
    del clip["transitionIn"]
    clip["effects"] = [{"type": "silhouette_white"}]
    assert "SCHEMA" in _codes(template)
    clip["effects"] = []
    title = next(la for la in template["layers"] if la["type"] == "text")
    title["style"]["italic"] = True  # italic stays a text style
    assert check_project(template) == []


def test_stabilization_keys_stay_in_the_continuous_slot_interval(template: dict[str, Any]) -> None:
    from copycut_schema.stabilization import offset_at, trim_stabilization

    track = {
        "zoom": 1.15,
        "keyframes": [{"tMs": 0, "dx": 0.0, "dy": 0.0}, {"tMs": 500, "dx": 0.10, "dy": -0.10}],
    }
    trimmed = trim_stabilization(track, 100, 400)
    assert [k["tMs"] for k in trimmed["keyframes"]] == [0, 300]
    assert offset_at(trimmed["keyframes"], 150) == pytest.approx(offset_at(track["keyframes"], 250))
    project = _fill(template)
    project["assets"][0].update(width=1920, height=1080)
    layer = _first_region(project)
    layer["slot"]["source"]["stabilize"] = track
    assert check_project(project) == []
    track["keyframes"][1]["tMs"] = layer["endMs"] + 1
    assert "KEYFRAME_ORDER" in _codes(project)
