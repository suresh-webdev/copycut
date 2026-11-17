"""use_template_section: one section of the music, cut exactly, with the song offset."""

from __future__ import annotations

from typing import Any

import pytest

from copycut_schema import OperationError, apply_operation


def _code(doc: dict[str, Any], op: dict[str, Any]) -> str:
    with pytest.raises(OperationError) as err:
        apply_operation(doc, op)
    return err.value.code


def test_use_template_section_keeps_only_that_section(project: dict[str, Any]) -> None:
    out = apply_operation(project, {"op": "use_template_section", "section": "intro_strips"})
    assert out["meta"]["durationMs"] == 3567
    ids = {la["id"] for la in out["layers"]}
    assert ids == {"hero", *(f"strip_{i}" for i in range(1, 7)), "hero_cut", "hero_flash"}
    # notes about layers that are gone go with them; project-wide notes stay
    assert all(w.get("layerId") in (None, *ids) for w in out["warnings"])
    assert any("layerId" not in w for w in out["warnings"])
    assert out["music"]["offsetMs"] == 0  # the opening section: the song still starts at 0
    assert out["music"]["sections"] == [{"name": "intro_strips", "startMs": 0}]
    assert out["music"]["beatsMs"] == [b for b in project["music"]["beatsMs"] if b < 3567]


def test_use_template_section_later_section_moves_music_and_layers(
    project: dict[str, Any],
) -> None:
    out = apply_operation(project, {"op": "use_template_section", "section": "montage"})
    assert out["meta"]["durationMs"] == 13500 - 5900
    assert out["music"]["offsetMs"] == 5900  # the song plays from the section's start
    assert out["music"]["sections"] == [{"name": "montage", "startMs": 0}]
    assert out["music"]["beatsMs"] == [
        b - 5900 for b in project["music"]["beatsMs"] if 5900 <= b < 13500
    ]
    assert min(la["startMs"] for la in out["layers"]) == 0
    assert max(la["endMs"] for la in out["layers"]) == 7600
    # the title started before the section: it is cut at 0, its finished scramble not replayed
    title = next(la for la in out["layers"] if la["id"] == "title_main")
    assert title["startMs"] == 0 and title["animation"]["in"] == "none"
    before = {la["id"]: la for la in project["layers"]}
    for layer in out["layers"]:
        if layer["type"] == "video_region" and layer["slot"]["source"]:
            old = before[layer["id"]]
            assert layer["startMs"] == max(old["startMs"], 5900) - 5900
        if "startBeat" in layer:
            beat = out["music"]["beatsMs"][layer["startBeat"]]
            assert beat == project["music"]["beatsMs"][before[layer["id"]]["startBeat"]] - 5900


def test_use_template_section_trims_a_clip_at_its_start(project: dict[str, Any]) -> None:
    project["layers"] = [la for la in project["layers"] if la["id"] in ("hero", "hero_cut")]
    project["music"]["sections"] = [{"name": "a", "startMs": 0}, {"name": "b", "startMs": 500}]
    project["meta"]["durationMs"] = 1067
    hero = next(la for la in project["layers"] if la["id"] == "hero")
    out = apply_operation(project, {"op": "use_template_section", "section": "b"})
    new = next(la for la in out["layers"] if la["id"] == "hero")
    assert (new["startMs"], new["endMs"]) == (0, 567)
    assert new["slot"]["source"]["inMs"] == hero["slot"]["source"]["inMs"] + 500  # same footage
    assert new["slot"]["source"]["outMs"] == hero["slot"]["source"]["outMs"]


def test_use_template_section_trims_clips_running_past_its_end(
    project: dict[str, Any],
) -> None:
    project["layers"] = [la for la in project["layers"] if not la["id"].startswith("strip_")]
    project["music"]["sections"] = [{"name": "a", "startMs": 0}, {"name": "b", "startMs": 1000}]
    out = apply_operation(project, {"op": "use_template_section", "section": "a"})
    assert {la["id"] for la in out["layers"]} == {"hero", "hero_cut"}
    for layer in out["layers"]:
        source = layer["slot"]["source"]
        assert layer["endMs"] == 1000
        assert source["outMs"] - source["inMs"] == 1000 - layer["startMs"]


def test_use_template_section_rejects(project: dict[str, Any]) -> None:
    op = {"op": "use_template_section", "section": "montage"}
    assert _code(project, {**op, "section": "nope"}) == "UNKNOWN_SECTION"
    assert _code(project, {**op, "section": 3}) == "BAD_OPERATION"
    # the strips' closing animation runs past 1000 ms: cutting it there would change it
    project["music"]["sections"] = [{"name": "a", "startMs": 0}, {"name": "b", "startMs": 1000}]
    assert _code(project, {**op, "section": "a"}) == "SECTION_SPLITS_ANIMATION"
    # starting at 4000 ms would cut into the title's 1400 ms scramble (it begins at 3967)
    project["layers"] = [la for la in project["layers"] if la["type"] == "text"]
    project["music"]["sections"] = [{"name": "a", "startMs": 0}, {"name": "b", "startMs": 4000}]
    assert _code(project, {**op, "section": "b"}) == "SECTION_SPLITS_ANIMATION"


def _two_sections(project: dict[str, Any], cut: int) -> dict[str, Any]:
    """Only `hero` (0-1067 ms, static box) with a section boundary at `cut`."""
    project["layers"] = [la for la in project["layers"] if la["id"] == "hero"]
    project["music"]["sections"] = [{"name": "a", "startMs": 0}, {"name": "b", "startMs": cut}]
    return project


def test_exit_fade_after_the_cut_is_dropped(project: dict[str, Any]) -> None:
    doc = _two_sections(project, 500)
    doc["layers"][0]["transitionOut"] = {"type": "fade", "durationMs": 300}  # 767-1067 ms
    out = apply_operation(doc, {"op": "use_template_section", "section": "a"})
    # the original is fully visible up to 500 ms: no fade may appear before the new end
    assert out["layers"][0]["transitionOut"] == {"type": "cut"}
    assert out["layers"][0]["endMs"] == 500


def test_exit_fade_running_at_the_cut_is_refused(project: dict[str, Any]) -> None:
    doc = _two_sections(project, 900)
    doc["layers"][0]["transitionOut"] = {"type": "fade", "durationMs": 300}  # 767-1067 ms
    op = {"op": "use_template_section", "section": "a"}
    assert _code(doc, op) == "SECTION_SPLITS_ANIMATION"


def test_text_exit_animation_follows_the_same_rule(project: dict[str, Any]) -> None:
    project["layers"] = [la for la in project["layers"] if la["id"] == "title_main"]
    title = project["layers"][0]  # 3967-13400 ms
    title["animation"] = {"in": "none", "out": "fade", "durationMs": 1000}  # out 12400-13400
    op = {"op": "use_template_section", "section": "a"}
    project["music"]["sections"] = [{"name": "a", "startMs": 0}, {"name": "b", "startMs": 10000}]
    out = apply_operation(project, op)
    assert out["layers"][0]["animation"]["out"] == "none"
    project["music"]["sections"][1]["startMs"] = 12900  # inside the exit
    assert _code(project, op) == "SECTION_SPLITS_ANIMATION"
