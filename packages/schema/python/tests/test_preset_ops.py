"""Editor operations on 1.1 projects (ADR 0003): edits are presets on any layer."""

from __future__ import annotations

from typing import Any

import pytest

from copycut_schema.migrate import migrate
from copycut_schema.operations import OperationError, apply_operation


def _layer(doc: dict[str, Any], layer_id: str) -> dict[str, Any]:
    found: dict[str, Any] = next(la for la in doc["layers"] if la["id"] == layer_id)
    return found


def _clip_ids(doc: dict[str, Any]) -> list[str]:
    return [la["id"] for la in doc["layers"] if la["type"] == "video_region" and "cutout" not in la]


def test_set_transition_on_a_1_1_project_writes_a_fade_preset(project: dict[str, Any]) -> None:
    doc = migrate(project)
    clip = _clip_ids(doc)[3]
    out = apply_operation(doc, {"op": "set_transition", "layerId": clip, "side": "in",
                                "transition": {"type": "fade", "durationMs": 66}})  # fmt: skip
    assert _layer(out, clip)["presets"] == [{"name": "fade_in", "fromMs": 0, "toMs": 66}]
    assert _layer(out, clip)["tracks"]["opacity"][0]["v"] == 0
    back = apply_operation(out, {"op": "set_transition", "layerId": clip, "side": "in",
                                 "transition": {"type": "cut"}})  # fmt: skip
    assert "presets" not in _layer(back, clip) and "tracks" not in _layer(back, clip)


def test_any_preset_goes_on_any_layer_and_comes_off(project: dict[str, Any]) -> None:
    doc = migrate(project)
    doc["presets"] = {"spin_in": {"writes": {"rotate": [{"t": 0, "v": -90}, {"t": 1, "v": 0}]}}}
    text = next(la["id"] for la in doc["layers"] if la["type"] == "text")
    out = apply_operation(doc, {"op": "apply_preset", "layerId": text, "name": "spin_in",
                                "side": "in", "durationMs": 300})  # fmt: skip
    assert _layer(out, text)["tracks"]["rotate"] == [{"tMs": 0, "v": -90.0}, {"tMs": 300, "v": 0}]
    clip = _clip_ids(out)[2]
    out = apply_operation(out, {"op": "apply_preset", "layerId": clip, "name": "sepia",
                                "params": {"strength": 0.6}})  # fmt: skip
    assert _layer(out, clip)["tracks"]["sepia"][0]["v"] == 0.6
    out = apply_operation(out, {"op": "remove_preset", "layerId": clip, "name": "sepia"})
    assert "tracks" not in _layer(out, clip)
    with pytest.raises(OperationError):  # 1.0 projects have no presets
        apply_operation(project, {"op": "apply_preset", "layerId": clip, "name": "sepia"})
    with pytest.raises(OperationError):
        apply_operation(out, {"op": "apply_preset", "layerId": clip, "name": "no_such"})


def test_snap_to_beat_keeps_an_exit_at_the_end(project: dict[str, Any]) -> None:
    doc = migrate(project)
    for clip in _clip_ids(doc):  # the first clip whose cut can move to a beat
        length = _layer(doc, clip)["endMs"] - _layer(doc, clip)["startMs"]
        faded = apply_operation(doc, {"op": "apply_preset", "layerId": clip, "name": "fade_out",
                                      "side": "out", "durationMs": length // 2})  # fmt: skip
        try:
            out = apply_operation(faded, {"op": "snap_to_beat", "layerId": clip})
        except OperationError:
            continue
        layer = _layer(out, clip)
        assert layer["endMs"] - layer["startMs"] != length
        assert layer["presets"][0]["toMs"] == layer["endMs"] - layer["startMs"]
        return
    raise AssertionError("no clip could snap to a beat")


def test_a_section_keeps_held_looks_and_drops_finished_entrances(project: dict[str, Any]) -> None:
    doc = migrate(project)
    hero = next(la for la in doc["layers"] if la["type"] == "video_region" and "cutout" not in la
                and "mask" not in la and la["endMs"] - la["startMs"] > 300)  # fmt: skip
    # the project is just that clip, with a section starting 100 ms into it
    doc["layers"] = [hero]
    doc["warnings"] = []
    doc["music"]["sections"] = [{"name": "a", "startMs": 0},
                                {"name": "b", "startMs": hero["startMs"] + 100}]  # fmt: skip
    inside = doc["music"]["sections"][1]
    doc = apply_operation(doc, {"op": "apply_preset", "layerId": hero["id"], "name": "sepia"})
    doc = apply_operation(doc, {"op": "apply_preset", "layerId": hero["id"], "name": "fade_in",
                                "side": "in", "durationMs": 66})  # fmt: skip
    out = apply_operation(doc, {"op": "use_template_section", "section": inside["name"]})
    layer = _layer(out, hero["id"])
    assert [u["name"] for u in layer["presets"]] == ["sepia"]  # the fade-in had played
    assert layer["presets"][0] == {**layer["presets"][0], "fromMs": 0,
                                   "toMs": layer["endMs"] - layer["startMs"]}  # fmt: skip
    # an animation running across the cut is refused, like a fade or a box move
    doc2 = apply_operation(doc, {"op": "remove_preset", "layerId": hero["id"], "name": "fade_in"})
    cut = inside["startMs"] - hero["startMs"]
    doc2 = apply_operation(doc2, {"op": "apply_preset", "layerId": hero["id"], "name": "push_in",
                                  "fromMs": 0, "toMs": cut + 50})  # fmt: skip
    with pytest.raises(OperationError):
        apply_operation(doc2, {"op": "use_template_section", "section": inside["name"]})


def test_moving_a_layers_edges_carries_its_windows() -> None:
    from copycut_schema.preset_ops import move_layer_edges

    layer = {"startMs": 1000, "endMs": 2000, "presets": [
        {"name": "fade_in", "fromMs": 0, "toMs": 100},
        {"name": "negative", "fromMs": 400, "toMs": 500},
        {"name": "fade_out", "fromMs": 900, "toMs": 1000},
    ]}  # fmt: skip
    move_layer_edges(layer, 1200, 1800)  # 200 ms off each end
    assert layer["presets"] == [
        {"name": "fade_in", "fromMs": 0, "toMs": 100},
        {"name": "negative", "fromMs": 200, "toMs": 300},  # same moment on screen
        {"name": "fade_out", "fromMs": 500, "toMs": 600},  # still at the end
    ]
    move_layer_edges(layer, 1500, 1800)  # the negative window is now before the start
    assert [u["name"] for u in layer["presets"]] == ["fade_in", "fade_out"]
