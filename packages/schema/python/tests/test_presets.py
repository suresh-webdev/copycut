"""Presets and blocks (ADR 0003): edits as data, expanded into per-property tracks."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from copycut_schema import check_project
from copycut_schema.presets import PresetError, evaluate, expand_presets, registry

REPO = Path(__file__).resolve().parents[4]


@pytest.fixture
def doc() -> dict[str, Any]:
    d: dict[str, Any] = json.loads((REPO / "templates/himachal_v1.json").read_text())
    return d


def _clip(doc: dict[str, Any]) -> dict[str, Any]:
    c: dict[str, Any] = next(la for la in doc["layers"] if la["type"] == "video_region")
    return c


def _codes(doc: dict[str, Any]) -> set[str]:
    return {i.code for i in check_project(doc)}


def test_expressions_take_numbers_params_and_arithmetic_only() -> None:
    assert evaluate("1 + 0.25*{strength}", {"strength": 0.5}) == 1.125
    assert evaluate("max(0, -{a}) / 2", {"a": 4}) == 0.0
    assert evaluate(3, {}) == 3.0
    for bad in ("__import__('os')", "{a}.real", "open('x')", "2**10", "[1]", "{b}", "1/0"):
        with pytest.raises(PresetError):
            evaluate(bad, {"a": 1})


def test_every_registry_preset_expands_with_its_defaults(doc: dict[str, Any]) -> None:
    assert {"fade_in", "zoom_blur_in", "negative", "reveal", "glitch", "flash"} <= set(registry())
    for name in registry():
        layer = _clip(doc)
        layer.pop("tracks", None)
        layer["clip"], layer["slices"] = {"shape": "star"}, {"count": 6, "seed": 1}
        layer["presets"] = [{"name": name, "fromMs": 0, "toMs": 100}]
        expand_presets(doc)
        assert layer["tracks"], name


def test_a_preset_fills_neutral_before_it_and_two_windows_share_a_property(
    doc: dict[str, Any],
) -> None:
    layer = _clip(doc)
    length = layer["endMs"] - layer["startMs"]
    layer["presets"] = [
        {"name": "zoom_blur_out", "fromMs": length - 100, "toMs": length},
        {"name": "zoom_blur_in", "fromMs": 0, "toMs": 100, "params": {"strength": 0.5}},
    ]
    expand_presets(doc)
    scale = layer["tracks"]["scale"]
    assert scale[0] == {"tMs": 0, "v": 1.125}
    assert scale[1] == {"tMs": 100, "v": 1, "ease": "hold"}  # holds until the second window
    assert scale[-1] == {"tMs": length, "v": 1.25}
    assert check_project(doc) == []


def test_a_negative_window_in_the_middle_starts_neutral(doc: dict[str, Any]) -> None:
    layer = _clip(doc)
    layer["presets"] = [{"name": "negative", "fromMs": 200, "toMs": 260}]
    expand_presets(doc)
    assert layer["tracks"]["invert"] == [
        {"tMs": 0, "v": 0, "ease": "hold"},
        {"tMs": 200, "v": 1, "ease": "hold"},
        {"tMs": 260, "v": 0},
    ]


def test_presets_and_tracks_must_agree(doc: dict[str, Any]) -> None:
    layer = _clip(doc)
    layer["presets"] = [{"name": "fade_in", "fromMs": 0, "toMs": 300}]
    expand_presets(doc)
    stale = copy.deepcopy(doc)
    _clip(stale)["tracks"]["opacity"][0]["v"] = 0.5
    assert "PRESET_STALE" in _codes(stale)
    overlap = copy.deepcopy(doc)
    _clip(overlap)["presets"].append({"name": "fade_out", "fromMs": 200, "toMs": 400})
    assert "PRESET_OVERLAP" in _codes(overlap)
    unknown = copy.deepcopy(doc)
    _clip(unknown)["presets"] = [{"name": "nope", "fromMs": 0, "toMs": 300}]
    assert "UNKNOWN_PRESET" in _codes(unknown)
    out_of_range = copy.deepcopy(doc)
    _clip(out_of_range)["presets"] = [
        {"name": "zoom_blur_in", "fromMs": 0, "toMs": 300, "params": {"strength": 3}}
    ]
    assert "PRESET_PARAMS" in _codes(out_of_range)


def test_a_template_can_bring_its_own_preset(doc: dict[str, Any]) -> None:
    doc["presets"] = {
        "spin_in": {
            "params": {"turns": {"min": 0, "max": 4, "default": 1}},
            "writes": {"rotate": [{"t": 0, "v": "-360*{turns}"}, {"t": 1, "v": 0}]},
        }
    }
    layer = _clip(doc)
    layer["presets"] = [{"name": "spin_in", "fromMs": 0, "toMs": 400, "params": {"turns": 0.5}}]
    expand_presets(doc)
    assert layer["tracks"]["rotate"] == [{"tMs": 0, "v": -180.0}, {"tMs": 400, "v": 0}]
    assert check_project(doc) == []
    doc["presets"]["spin_in"]["writes"]["rotate"][0]["v"] = "__import__('os').system('x')"
    assert "PRESET_EXPRESSION" in _codes(doc)


def test_blocks_need_their_shapes_and_mattes_their_layers(doc: dict[str, Any]) -> None:
    layer = _clip(doc)
    layer["tracks"] = {"clipProgress": [{"tMs": 0, "v": 0}, {"tMs": 100, "v": 1}]}
    assert "BLOCK_MISSING" in _codes(doc)
    layer["clip"] = {"shape": "tiles", "cols": 2, "rows": 2, "order": [0, 1, 1, 3]}
    assert "CLIP_PARAMS" in _codes(doc)
    layer["clip"]["order"] = [3, 0, 2, 1]
    layer["matte"] = {"layerId": "nope"}
    assert "UNKNOWN_LAYER" in _codes(doc)
    layer["matte"] = {"layerId": next(la["id"] for la in doc["layers"] if la["type"] == "text")}
    layer["tracks"]["opacity"] = [{"tMs": 0, "v": 2}]
    assert "TRACK_RANGE" in _codes(doc)


def test_a_pin_keeps_time_and_a_convex_shape(doc: dict[str, Any]) -> None:
    text = next(la for la in doc["layers"] if la["type"] == "text")
    square = [[0.6, 0.5], [0.9, 0.45], [0.85, 0.8], [0.62, 0.7]]
    text["pin"] = {
        "rect": {"x": 0.2, "y": 0.4, "w": 0.6, "h": 0.2},
        "keyframes": [{"tMs": 0, "corners": square}, {"tMs": 100, "corners": square}],
    }
    assert not check_project(doc)
    text["pin"]["keyframes"][1]["tMs"] = 0
    assert "TRACK_ORDER" in _codes(doc)
    text["pin"]["keyframes"][1]["tMs"] = text["endMs"] - text["startMs"] + 1
    assert "TRACK_ORDER" in _codes(doc)
    text["pin"]["keyframes"][1]["tMs"] = 100
    # two corners swapped: the picture folds over itself
    text["pin"]["keyframes"][0]["corners"] = [square[0], square[2], square[1], square[3]]
    assert "PIN_SHAPE" in _codes(doc)
    # a pin is for text only
    _clip(doc)["pin"] = copy.deepcopy(text["pin"])
    assert "SCHEMA" in _codes(doc)


def test_a_white_flash_is_a_shape_layer_with_a_preset(doc: dict[str, Any]) -> None:
    doc["layers"].append(
        {
            "id": "flash_1", "type": "shape", "startMs": 1000, "endMs": 1200, "zIndex": 20,
            "fill": {"kind": "solid", "color": "#FFFFFF"},
            "presets": [{"name": "flash", "fromMs": 0, "toMs": 200}],
        }
    )  # fmt: skip
    expand_presets(doc)
    assert doc["layers"][-1]["tracks"]["opacity"][1] == {"tMs": 100, "v": 1}
    assert check_project(doc) == []
