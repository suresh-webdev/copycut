"""Editor operations: pure, validated, never able to break a project invariant."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from copycut_schema import (
    OperationError,
    ProjectValidationError,
    apply_operation,
    check_project,
    operations,
    refresh_upscale_warnings,
)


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


def test_a_text_drawn_twice_is_edited_as_one(project: dict[str, Any]) -> None:
    """A title's outline or glow is a second layer with the same words, place and time."""
    title = _layer(project, "title_main")
    glow = {**copy.deepcopy(title), "id": "title_glow"}
    glow["style"] = {**glow["style"], "color": "#FFAA00", "outlineRel": 0.003}
    project["layers"].append(glow)
    out = apply_operation(project, {"op": "edit_text", "layerId": "title_main", "text": "GOA"})
    assert _layer(out, "title_glow")["text"] == "GOA"
    style = {"sizeRel": 0.2, "color": "#00FF00"}
    out = apply_operation(out, {"op": "set_text_style", "layerId": "title_main", "style": style})
    assert _layer(out, "title_main")["style"]["color"] == "#00FF00"
    # the size they shared follows, the copy's own colour and outline stay
    assert _layer(out, "title_glow")["style"]["sizeRel"] == 0.2
    assert _layer(out, "title_glow")["style"]["color"] == "#FFAA00"
    assert _layer(out, "title_glow")["style"]["outlineRel"] == 0.003
    # the other way round too, and a text elsewhere is left alone
    out = apply_operation(out, {"op": "edit_text", "layerId": "title_glow", "text": "LEH"})
    assert _layer(out, "title_main")["text"] == "LEH"
    assert all(la["text"] != "LEH" for la in out["layers"] if la["id"].startswith("tag_"))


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
    # a fade is a fade_in preset (ADR 0003)
    assert _layer(out, "feat_02")["presets"] == [{"name": "fade_in", "fromMs": 0, "toMs": 200}]
    with pytest.raises(OperationError):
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
    refresh_upscale_warnings(doc)
    assert [w["code"] for w in doc["warnings"]] == (["UPSCALE"] if warned else [])


def test_operations_keep_upscale_warnings_current(project: dict[str, Any]) -> None:
    project["assets"][0].update(width=1080, height=1920)
    crop = {"x": 0, "y": 0, "w": 0.1, "h": 0.1}
    zoomed = apply_operation(project, {"op": "set_crop", "layerId": "feat_05", "crop": crop})
    assert {"UPSCALE"} == {w["code"] for w in zoomed["warnings"] if w.get("layerId") == "feat_05"}
    reset = apply_operation(zoomed, {"op": "set_crop", "layerId": "feat_05", "crop": None})
    assert not [w for w in reset["warnings"] if w.get("layerId") == "feat_05"]


def test_snap_to_beat_moves_the_shared_cut_and_keeps_footage_in_place(
    project: dict[str, Any],
) -> None:
    before = {i: copy.deepcopy(_layer(project, i)) for i in ("feat_01", "feat_02")}
    out = apply_operation(project, {"op": "snap_to_beat", "layerId": "feat_01"})
    a, b = _layer(out, "feat_01"), _layer(out, "feat_02")
    # cut 14367 -> beat 14466, on the nearest frame at 30 fps (434) = 14467
    assert a["endMs"] == b["startMs"] == 14467
    assert b["startBeat"] == project["music"]["beatsMs"].index(14466)
    # the footage shown at every moment is unchanged: only the cut moved
    assert a["slot"]["source"]["inMs"] == before["feat_01"]["slot"]["source"]["inMs"]
    assert a["slot"]["source"]["outMs"] == before["feat_01"]["slot"]["source"]["outMs"] + 100
    assert b["slot"]["source"]["inMs"] == before["feat_02"]["slot"]["source"]["inMs"] + 100
    assert b["slot"]["source"]["outMs"] == before["feat_02"]["slot"]["source"]["outMs"]
    assert b["slot"]["signature"]["minContinuousMs"] == 933  # capped to the shorter slot
    assert _code(out, {"op": "snap_to_beat", "layerId": "feat_01"}) == "ALREADY_ON_BEAT"


def test_snap_to_beat_keeps_linked_cutouts_continuous(project: dict[str, Any]) -> None:
    cut_before = _layer(project, "feat_04_pre")["slot"]["source"]
    out = apply_operation(project, {"op": "snap_to_beat", "layerId": "feat_03"})
    assert _layer(out, "feat_04")["startMs"] == 16467
    assert _layer(out, "feat_04_pre")["slot"]["source"] == cut_before
    assert check_project(out) == []


def test_snap_to_beat_stretches_the_clip_animation(project: dict[str, Any]) -> None:
    out = apply_operation(project, {"op": "snap_to_beat", "layerId": "mont_09"})
    for layer_id in ("mont_09", "mont_10"):
        layer = _layer(out, layer_id)
        assert layer["mask"]["keyframes"][-1]["tMs"] == layer["endMs"] - layer["startMs"]
    assert _layer(out, "mont_09")["endMs"] == 7000


@pytest.mark.parametrize(
    ("layer_id", "code"),
    [
        ("hero", "NO_NEXT_CLIP"),  # the strips above it are another track
        ("feat_11", "NO_NEXT_CLIP"),  # last clip
        ("mont_01", "ALREADY_ON_BEAT"),
        ("mont_02", "OUT_OF_RANGE"),  # nearest beat would leave mont_02 with no frames
        ("hero_cut", "WRONG_LAYER_TYPE"),
        ("title_main", "WRONG_LAYER_TYPE"),
    ],
)
def test_snap_to_beat_rejects(project: dict[str, Any], layer_id: str, code: str) -> None:
    assert _code(project, {"op": "snap_to_beat", "layerId": layer_id}) == code


def test_snap_to_beat_needs_beats_and_footage(project: dict[str, Any]) -> None:
    # the cut 20000 -> beat 19876 starts feat_10 earlier, but it already uses clip_b's first frame
    _layer(project, "feat_10")["slot"]["source"] = {"assetId": "clip_b", "inMs": 0, "outMs": 267}
    assert _code(project, {"op": "snap_to_beat", "layerId": "feat_09"}) == "OUT_OF_RANGE"
    project["music"]["beatsMs"] = []
    assert _code(project, {"op": "snap_to_beat", "layerId": "feat_01"}) == "NO_BEATS"


def test_reorder_slots_moves_footage_not_layout(project: dict[str, Any]) -> None:
    src5 = _layer(project, "feat_05")["slot"]["source"]
    src6 = _layer(project, "feat_06")["slot"]["source"]
    out = apply_operation(project, {"op": "reorder_slots", "layerIds": ["feat_06", "feat_05"]})
    a, b = _layer(out, "feat_05"), _layer(out, "feat_06")
    assert (a["startMs"], a["endMs"]) == (16800, 17833)  # timing stays the template's
    assert a["slot"]["source"] == {
        "assetId": "clip",
        "inMs": src6["inMs"],
        "outMs": src6["inMs"] + 1033,
    }
    assert b["slot"]["source"] == {
        "assetId": "clip",
        "inMs": src5["inMs"],
        "outMs": src5["inMs"] + 500,
    }


def test_reorder_slots_cutouts_follow_their_slot(project: dict[str, Any]) -> None:
    new_in = _layer(project, "feat_05")["slot"]["source"]["inMs"]
    out = apply_operation(project, {"op": "reorder_slots", "layerIds": ["feat_05", "feat_04"]})
    # feat_04_pre is matted from the same clip: it moves to the moment feat_04 now shows
    cut = _layer(out, "feat_04_pre")["slot"]["source"]
    assert cut["inMs"] == new_in + 15833 - 16333
    # footage the cut-out was not matted from: emptied, never stitched from another clip
    swapped = apply_operation(
        project, {"op": "swap_source", "layerId": "feat_05", "assetId": "clip_b", "inMs": 0}
    )
    out = apply_operation(swapped, {"op": "reorder_slots", "layerIds": ["feat_05", "feat_04"]})
    assert _layer(out, "feat_04_pre")["slot"]["source"] is None


def test_reorder_slots_rejects_footage_too_short_for_its_new_slot(
    project: dict[str, Any],
) -> None:
    _layer(project, "feat_06")["slot"]["source"] = {
        "assetId": "clip_b",
        "inMs": 59_500,
        "outMs": 60_000,
    }
    op = {"op": "reorder_slots", "layerIds": ["feat_06", "feat_05"]}
    assert _code(project, op) == "OUT_OF_RANGE"


@pytest.mark.parametrize(
    ("ids", "code"),
    [
        (["feat_05"], "BAD_OPERATION"),
        (["feat_05", "feat_05"], "BAD_OPERATION"),
        (["feat_05", 3], "BAD_OPERATION"),
        (["feat_05", "nope"], "UNKNOWN_LAYER"),
        (["feat_05", "title_main"], "WRONG_LAYER_TYPE"),
        (["feat_04", "feat_04_pre"], "WRONG_LAYER_TYPE"),
    ],
)
def test_reorder_slots_rejects(project: dict[str, Any], ids: list[Any], code: str) -> None:
    assert _code(project, {"op": "reorder_slots", "layerIds": ids}) == code


def test_add_clip_appends_a_full_frame_clip(project: dict[str, Any]) -> None:
    out = apply_operation(
        project, {"op": "add_clip", "assetId": "clip_b", "inMs": 1000, "outMs": 2500}
    )
    layer = _layer(out, "added_01")
    assert (layer["startMs"], layer["endMs"]) == (21800, 23300)
    assert out["meta"]["durationMs"] == 23300
    assert layer["slot"]["source"] == {"assetId": "clip_b", "inMs": 1000, "outMs": 2500}
    assert layer["geometry"]["fit"] == "cover"
    assert "transitionIn" not in layer and "presets" not in layer  # a plain cut
    again = apply_operation(out, {"op": "add_clip", "assetId": "clip", "inMs": 0, "outMs": 50})
    second = _layer(again, "added_02")  # unique id; 50 ms rounds to 2 whole frames
    assert (second["startMs"], second["endMs"]) == (23300, 23367)
    assert second["slot"]["source"]["outMs"] == 67


def test_add_clip_rejects(project: dict[str, Any]) -> None:
    op = {"op": "add_clip", "assetId": "clip_b", "inMs": 1000, "outMs": 1000}
    assert _code(project, op) == "BAD_OPERATION"
    assert _code(project, {**op, "outMs": 1010}) == "OUT_OF_RANGE"  # under one frame
    assert _code(project, {**op, "assetId": "clip_cut", "outMs": 2000}) == "ASSET_KIND"
    for bad in ({"assetId": "ghost", "outMs": 2000}, {"inMs": 59_000, "outMs": 61_000}):
        with pytest.raises(ProjectValidationError):
            apply_operation(project, {**op, **bad})
    with pytest.raises(ProjectValidationError):  # audio cannot be a clip
        apply_operation(project, {**op, "assetId": "song", "outMs": 2000})


def test_set_color_strength_grades_a_clip_and_its_cutouts(project: dict[str, Any]) -> None:
    out = apply_operation(
        project, {"op": "set_color_strength", "layerId": "feat_04", "strength": 0.6}
    )
    grade = {"type": "color_grade", "params": {"look": "cinematic", "strength": 0.6}}
    assert _layer(out, "feat_04")["effects"] == [grade]
    assert _layer(out, "feat_04_pre")["effects"] == [grade]
    assert _layer(out, "feat_05")["effects"] == []
    off = apply_operation(out, {"op": "set_color_strength", "layerId": "feat_04", "strength": 0})
    assert _layer(off, "feat_04")["effects"] == []


def test_set_color_strength_all_keeps_other_effects(project: dict[str, Any]) -> None:
    out = apply_operation(project, {"op": "set_color_strength", "layerId": "all", "strength": 1})
    regions = [la for la in out["layers"] if la["type"] == "video_region"]
    assert all(la["effects"][0]["type"] == "color_grade" for la in regions)
    flash = _layer(out, "hero_flash")  # its white silhouette is a preset (ADR 0003): kept
    assert [e["type"] for e in flash["effects"]] == ["color_grade"]
    assert [u["name"] for u in flash["presets"]] == ["silhouette_white"]
    off = apply_operation(out, {"op": "set_color_strength", "layerId": "all", "strength": 0})
    assert _layer(off, "hero_flash")["effects"] == []
    assert [u["name"] for u in _layer(off, "hero_flash")["presets"]] == ["silhouette_white"]


def test_set_color_strength_scales_an_auto_look_and_keeps_it_at_zero(
    project: dict[str, Any],
) -> None:
    look = {
        "look": "golden_warm",
        "strength": 0.8,
        "curves": {"r": [0.0, 1.0], "g": [0.0, 1.0], "b": [0.0, 1.0]},
        "saturation": 1.05,
        "skinProtect": 0.6,
    }
    _layer(project, "feat_04")["effects"] = [{"type": "color_grade", "params": look}]
    out = apply_operation(project, {"op": "set_color_strength", "layerId": "all", "strength": 0})
    assert _layer(out, "feat_04")["effects"] == [
        {"type": "color_grade", "params": {**look, "strength": 0}}
    ]
    assert _layer(out, "feat_05")["effects"] == []  # plain clips: 0 still removes the look


def test_set_color_strength_keeps_the_clip_correction_first(project: dict[str, Any]) -> None:
    correct = {
        "type": "color_correct",
        "params": {"gains": [1.0, 1.0, 1.0], "scale": 1.1, "offset": -0.02, "gamma": 0.95},
    }
    _layer(project, "hero_flash")["effects"].insert(0, correct)
    out = apply_operation(project, {"op": "set_color_strength", "layerId": "all", "strength": 1})
    assert [e["type"] for e in _layer(out, "hero_flash")["effects"]] == [
        "color_correct",
        "color_grade",
    ]


@pytest.mark.parametrize(
    ("op", "code"),
    [
        ({"layerId": "feat_04", "strength": 1.5}, "OUT_OF_RANGE"),
        ({"layerId": "feat_04", "strength": -0.1}, "OUT_OF_RANGE"),
        ({"layerId": "feat_04", "strength": True}, "BAD_OPERATION"),
        ({"layerId": "feat_04"}, "BAD_OPERATION"),
        ({"layerId": "title_main", "strength": 0.5}, "WRONG_LAYER_TYPE"),
    ],
)
def test_set_color_strength_rejects(project: dict[str, Any], op: dict[str, Any], code: str) -> None:
    assert _code(project, {"op": "set_color_strength", **op}) == code


@pytest.mark.parametrize(
    "op",
    [
        {"op": "snap_to_beat", "layerId": "feat_03"},
        {"op": "reorder_slots", "layerIds": ["feat_05", "feat_04"]},
        {"op": "add_clip", "assetId": "clip_b", "inMs": 0, "outMs": 1000},
        {"op": "set_color_strength", "layerId": "all", "strength": 0.5},
        {"op": "use_template_section", "section": "intro_strips"},
    ],
)
def test_new_operations_never_mutate_their_input(
    project: dict[str, Any], op: dict[str, Any]
) -> None:
    before = copy.deepcopy(project)
    assert check_project(apply_operation(project, op)) == []
    assert project == before
