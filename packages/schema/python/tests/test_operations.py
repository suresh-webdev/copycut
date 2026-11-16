"""Editor operations: pure, validated, never able to break a project invariant."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from aurashot_schema import (
    OperationError,
    ProjectValidationError,
    apply_operation,
    check_project,
    operations,
)

REPO = Path(__file__).resolve().parents[4]


@pytest.fixture
def project() -> dict[str, Any]:
    """The Himachal template filled from one long clip plus its matted (alpha) copy."""
    doc: dict[str, Any] = json.loads((REPO / "templates/himachal_v1.json").read_text())
    doc["kind"] = "project"
    doc["assets"] = [
        {"id": "clip", "kind": "video", "durationMs": 120_000},
        {"id": "clip_b", "kind": "video", "durationMs": 60_000},
        {"id": "song", "kind": "audio", "durationMs": 30_000},
        {
            "id": "clip_cut",
            "kind": "video",
            "durationMs": 120_000,
            "alpha": True,
            "derivedFrom": {"assetId": "clip", "offsetMs": 0},
        },
    ]
    regions = [la for la in doc["layers"] if la["type"] == "video_region"]
    by_slot = {la["slot"]["slotId"]: la for la in regions}
    cursor = 10_000
    for layer in (la for la in regions if "cutout" not in la):
        length = layer["endMs"] - layer["startMs"]
        layer["slot"]["source"] = {"assetId": "clip", "inMs": cursor, "outMs": cursor + length}
        cursor += length
    for layer in (la for la in regions if "cutout" in la):
        linked = by_slot.get(layer["cutout"].get("continues", ""))
        start = 0
        if linked:
            start = linked["slot"]["source"]["inMs"] + layer["startMs"] - linked["startMs"]
        length = layer["endMs"] - layer["startMs"]
        layer["slot"]["source"] = {"assetId": "clip_cut", "inMs": start, "outMs": start + length}
    assert check_project(doc) == []
    return doc


def _layer(doc: dict[str, Any], layer_id: str) -> dict[str, Any]:
    layer: dict[str, Any] = next(la for la in doc["layers"] if la["id"] == layer_id)
    return layer


def _code(doc: dict[str, Any], op: dict[str, Any]) -> str:
    with pytest.raises(OperationError) as err:
        apply_operation(doc, op)
    return err.value.code


def test_operations_never_mutate_their_input(project: dict[str, Any]) -> None:
    before = copy.deepcopy(project)
    out = apply_operation(project, {"op": "edit_text", "layerId": "title_main", "text": "GOA"})
    assert project == before
    assert _layer(out, "title_main")["text"] == "GOA"


def test_edit_text_rejects_locked_and_oversized_text(project: dict[str, Any]) -> None:
    op = {"op": "edit_text", "layerId": "title_main", "text": "x" * 501}
    assert _code(project, op) == "TEXT_TOO_LONG"
    _layer(project, "title_main")["editable"] = False
    assert _code(project, {**op, "text": "GOA"}) == "NOT_EDITABLE"


def test_swap_source_keeps_slot_length(project: dict[str, Any]) -> None:
    out = apply_operation(
        project, {"op": "swap_source", "layerId": "feat_05", "assetId": "clip_b", "inMs": 4000}
    )
    layer = _layer(out, "feat_05")
    assert layer["slot"]["source"] == {
        "assetId": "clip_b",
        "inMs": 4000,
        "outMs": 4000 + layer["endMs"] - layer["startMs"],
    }


def test_swap_source_cannot_run_past_the_clip_or_use_unknown_footage(
    project: dict[str, Any],
) -> None:
    op = {"op": "swap_source", "layerId": "feat_05", "assetId": "clip_b", "inMs": 59_900}
    with pytest.raises(ProjectValidationError) as err:
        apply_operation(project, op)
    assert {i.code for i in err.value.issues} == {"CONTINUITY"}
    with pytest.raises(ProjectValidationError):
        apply_operation(project, {**op, "assetId": "nope", "inMs": 0})
    with pytest.raises(ProjectValidationError):  # audio cannot fill a video slot
        apply_operation(project, {**op, "assetId": "song", "inMs": 0})


def test_swap_source_empties_cutouts_of_the_old_footage(project: dict[str, Any]) -> None:
    out = apply_operation(
        project, {"op": "swap_source", "layerId": "feat_04", "assetId": "clip_b", "inMs": 0}
    )
    assert _layer(out, "feat_04_pre")["slot"]["source"] is None
    assert _layer(out, "hero_cut")["slot"]["source"] is not None  # other slots untouched


def test_slide_interval_moves_slot_and_its_cutouts_together(project: dict[str, Any]) -> None:
    before = _layer(project, "feat_04")["slot"]["source"]
    cut_before = _layer(project, "feat_04_pre")["slot"]["source"]
    out = apply_operation(project, {"op": "slide_interval", "layerId": "feat_04", "deltaMs": 400})
    after = _layer(out, "feat_04")["slot"]["source"]
    assert (after["inMs"], after["outMs"]) == (before["inMs"] + 400, before["outMs"] + 400)
    assert after["assetId"] == before["assetId"]
    assert _layer(out, "feat_04_pre")["slot"]["source"]["inMs"] == cut_before["inMs"] + 400


def test_slide_interval_stays_inside_the_clip(project: dict[str, Any]) -> None:
    op = {"op": "slide_interval", "layerId": "hero", "deltaMs": -999_999}
    assert _code(project, op) == "OUT_OF_RANGE"
    with pytest.raises(ProjectValidationError):
        apply_operation(project, {**op, "deltaMs": 999_999})


def test_set_transition_is_schema_checked(project: dict[str, Any]) -> None:
    fade = {"type": "fade", "durationMs": 200}
    out = apply_operation(
        project, {"op": "set_transition", "layerId": "feat_02", "transition": fade}
    )
    assert _layer(out, "feat_02")["transitionIn"] == fade
    with pytest.raises(ProjectValidationError):
        apply_operation(
            project,
            {"op": "set_transition", "layerId": "feat_02", "transition": {"type": "sparkle"}},
        )


def test_remove_slot_takes_its_cutouts_with_it(project: dict[str, Any]) -> None:
    out = apply_operation(project, {"op": "remove_slot", "layerId": "hero"})
    ids = {la["id"] for la in out["layers"]}
    assert not {"hero", "hero_cut", "hero_flash"} & ids
    assert "strip_1" in ids


def test_set_music(project: dict[str, Any]) -> None:
    out = apply_operation(project, {"op": "set_music", "assetId": "song"})
    assert out["music"]["assetId"] == "song"
    assert apply_operation(out, {"op": "set_music", "assetId": None})["music"]["assetId"] is None
    with pytest.raises(ProjectValidationError):  # a video is not a music track
        apply_operation(project, {"op": "set_music", "assetId": "clip"})


def test_no_operation_can_change_the_canvas(
    project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def widen(doc: dict[str, Any], _op: dict[str, Any]) -> None:
        doc["meta"]["width"] = 1920

    monkeypatch.setitem(operations._HANDLERS, "edit_text", widen)
    assert _code(project, {"op": "edit_text"}) == "CANVAS_LOCKED"
    assert _code(project, {"op": "set_output_format", "format": "landscape"}) == "UNKNOWN_OPERATION"


@pytest.mark.parametrize(
    ("op", "code"),
    [
        ({"op": "explode"}, "UNKNOWN_OPERATION"),
        ({}, "UNKNOWN_OPERATION"),
        ({"op": "edit_text", "layerId": "nope", "text": "x"}, "UNKNOWN_LAYER"),
        ({"op": "edit_text", "layerId": "hero", "text": "x"}, "WRONG_LAYER_TYPE"),
        ({"op": "edit_text", "layerId": "title_main"}, "BAD_OPERATION"),
        ({"op": "slide_interval", "layerId": "hero", "deltaMs": True}, "BAD_OPERATION"),
        ({"op": "slide_interval", "layerId": "hero", "deltaMs": "5"}, "BAD_OPERATION"),
        ({"op": "swap_source", "layerId": "hero", "assetId": "clip", "inMs": -1}, "BAD_OPERATION"),
    ],
)
def test_malformed_operations_are_rejected(
    project: dict[str, Any], op: dict[str, Any], code: str
) -> None:
    assert _code(project, op) == code


def test_templates_cannot_be_edited(project: dict[str, Any]) -> None:
    project["kind"] = "template"
    op = {"op": "edit_text", "layerId": "title_main", "text": "x"}
    assert _code(project, op) == "NOT_A_PROJECT"


def test_set_text_style_merges_and_is_schema_checked(project: dict[str, Any]) -> None:
    before = _layer(project, "title_main")["style"]
    op = {"op": "set_text_style", "layerId": "title_main", "style": {"color": "#FFD27A"}}
    after = _layer(apply_operation(project, op), "title_main")["style"]
    assert after == {**before, "color": "#FFD27A"}
    with pytest.raises(ProjectValidationError):  # not a colour
        apply_operation(project, {**op, "style": {"color": "sunset"}})
    assert _code(project, {**op, "style": {"shadow": 3}}) == "BAD_OPERATION"
    assert _code(project, {**op, "style": {}}) == "BAD_OPERATION"


def test_set_crop_reframes_and_resets(project: dict[str, Any]) -> None:
    crop = {"x": 0.25, "y": 0.1, "w": 0.5, "h": 0.5}
    out = apply_operation(project, {"op": "set_crop", "layerId": "feat_05", "crop": crop})
    assert _layer(out, "feat_05")["slot"]["source"]["crop"] == crop
    reset = apply_operation(out, {"op": "set_crop", "layerId": "feat_05", "crop": None})
    assert "crop" not in _layer(reset, "feat_05")["slot"]["source"]


def test_set_crop_must_stay_inside_the_frame(project: dict[str, Any]) -> None:
    op = {"op": "set_crop", "layerId": "feat_05", "crop": {"x": 0.8, "y": 0, "w": 0.5, "h": 1}}
    assert _code(project, op) == "OUT_OF_RANGE"
    assert _code(project, {**op, "crop": {"x": "a", "y": 0, "w": 1, "h": 1}}) == "OUT_OF_RANGE"
    _layer(project, "feat_05")["slot"]["source"] = None
    assert _code(project, {**op, "crop": None}) == "SLOT_EMPTY"


def _one_region(asset_size: tuple[int, int], crop: dict[str, float] | None = None) -> Any:
    source: dict[str, Any] = {"assetId": "a", "inMs": 0, "outMs": 1000}
    if crop:
        source["crop"] = crop
    return {
        "meta": {"width": 1080, "height": 1920},
        "assets": [{"id": "a", "kind": "video", "width": asset_size[0], "height": asset_size[1]}],
        "layers": [
            {
                "id": "r",
                "type": "video_region",
                "geometry": {"keyframes": [{"tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1}]},
                "slot": {"source": source},
            }
        ],
    }


@pytest.mark.parametrize(
    ("asset", "crop", "warned"),
    [
        ((1080, 1920), None, False),  # portrait phone clip in a 9:16 template: 1.0x
        ((1920, 1080), None, True),  # landscape clip filling 9:16: 1.78x
        ((3840, 2160), None, False),  # 4K landscape has the pixels: 0.89x
        ((1080, 1920), {"x": 0, "y": 0, "w": 0.5, "h": 0.5}, True),  # 2x zoom
    ],
)
def test_upscale_warning(
    asset: tuple[int, int], crop: dict[str, float] | None, warned: bool
) -> None:
    doc = _one_region(asset, crop)
    operations.refresh_upscale_warnings(doc)
    assert [w["code"] for w in doc["warnings"]] == (["UPSCALE"] if warned else [])


def test_operations_keep_upscale_warnings_current(project: dict[str, Any]) -> None:
    project["assets"][0].update(width=1080, height=1920)
    crop = {"x": 0, "y": 0, "w": 0.1, "h": 0.1}
    zoomed = apply_operation(project, {"op": "set_crop", "layerId": "feat_05", "crop": crop})
    assert {"UPSCALE"} == {w["code"] for w in zoomed["warnings"] if w.get("layerId") == "feat_05"}
    reset = apply_operation(zoomed, {"op": "set_crop", "layerId": "feat_05", "crop": None})
    assert not [w for w in reset["warnings"] if w.get("layerId") == "feat_05"]
