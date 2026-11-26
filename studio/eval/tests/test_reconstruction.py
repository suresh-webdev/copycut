from __future__ import annotations

import json
from dataclasses import astuple
from pathlib import Path
from typing import Any

import pytest

from copycut_eval import reference_plates as plates
from copycut_eval.reconstruction import RefInfo, build_recreation_project, parse_ssim_stats
from copycut_schema import check_project

REPO = Path(__file__).resolve().parents[3]
REF = RefInfo(width=720, height=1280, fps=30.0, duration_ms=21800, has_audio=True)


@pytest.fixture
def template() -> dict[str, Any]:
    data: dict[str, Any] = json.loads((REPO / "templates/himachal_v1.json").read_text())
    return data


def test_recreation_project_is_valid_and_keeps_continuity(template: dict[str, Any]) -> None:
    project = build_recreation_project(template, REF)
    assert check_project(project) == []
    assert (project["meta"]["width"], project["meta"]["height"]) == (720, 1280)
    for layer in project["layers"]:
        if layer["type"] != "video_region":
            continue
        src = layer["slot"]["source"]
        # one asset, one continuous interval: the slot's own time range of the reference
        assert src["assetId"] == ("ref_cutouts" if "cutout" in layer else "ref_video")
        assert (src["inMs"], src["outMs"]) == (layer["startMs"], layer["endMs"])
        box = layer["geometry"]["keyframes"][0]
        assert src["crop"]["w"] == pytest.approx(box["w"])


def test_recreation_does_not_mutate_template_and_plays_reference_audio(
    template: dict[str, Any],
) -> None:
    before = json.dumps(template, sort_keys=True)
    project = build_recreation_project(template, REF, font_family="Gill Sans")
    assert json.dumps(template, sort_keys=True) == before
    assert project["music"]["assetId"] == "ref_audio"
    fonts = {la["style"]["fontFamily"] for la in project["layers"] if la["type"] == "text"}
    assert fonts == {"Gill Sans"}


def test_no_audio_reference_leaves_music_unset(template: dict[str, Any]) -> None:
    silent = RefInfo(width=720, height=1280, fps=30.0, duration_ms=21800, has_audio=False)
    project = build_recreation_project(template, silent)
    assert project["music"]["assetId"] is None
    assert check_project(project) == []


def test_parse_ssim_stats() -> None:
    log = "\n".join(
        f"n:{i + 1} Y:0.9 U:0.9 V:0.9 All:{v:.6f} (10.0)" for i, v in enumerate([0.99, 0.5, 0.97])
    )
    s = parse_ssim_stats(log)
    assert (s.frames, s.minimum, s.median) == (3, 0.5, 0.97)
    assert s.worst_frames == [0, 1, 2]
    with pytest.raises(ValueError, match="no SSIM"):
        parse_ssim_stats("nothing here")


class TestReferencePlates:
    def test_cutout_episodes_merge_touching_ranges(self, template: dict[str, Any]) -> None:
        # hero_cut (5-37) and hero_flash (37-46) are one episode
        assert plates.cutout_episodes(template, 30.0) == [
            (5, 46),
            (417, 449),
            (475, 490),
            (593, 600),
        ]

    def test_plates_come_from_subject_free_frames(self, template: dict[str, Any]) -> None:
        jobs = plates.plate_jobs(template, 720, 1280, 30.0)
        episodes = plates.cutout_episodes(template, 30.0)
        for job in jobs:
            assert not any(start <= job.plate_frame < end for start, end in episodes)
            assert job.first <= job.last and job.w > 0 and job.h > 0
        by_range = {(j.first, j.last): j.plate_frame for j in jobs}
        assert by_range[(5, 31)] == 4  # hero: frame before the cut-out starts
        assert by_range[(5, 45)] == 46  # first strip: first frame after it ends
        assert by_range[(417, 430)] == 416 and by_range[(431, 448)] == 449  # two skies
        assert by_range[(475, 489)] == 474 and by_range[(593, 599)] == 592

    def test_text_mask_frame_shows_text_without_footage(self, template: dict[str, Any]) -> None:
        text = plates.text_cleanup(template, 30.0)
        assert text == plates.TextCleanup(mask_frame=176, first=119, last=401)

    def test_template_without_text_or_cutouts_needs_no_cleanup(
        self, template: dict[str, Any]
    ) -> None:
        template["layers"] = [
            la for la in template["layers"] if la["type"] != "text" and "cutout" not in la
        ]
        assert plates.text_cleanup(template, 30.0) is None
        assert plates.plate_jobs(template, 720, 1280, 30.0) == []
        assert "removelogo" not in plates.clean_plate_graph([], None, "m.png")

    def test_text_and_subjects_with_no_clean_frame_stay_in_the_plate(
        self, template: dict[str, Any]
    ) -> None:
        # most Reels (unlike Himachal): text always over footage, a subject on screen for its
        # clip's whole life; nothing to erase them with, so the score shows it, no crash
        cut = next(la for la in template["layers"] if "cutout" in la)
        under = next(
            la
            for la in template["layers"]
            if la.get("slot", {}).get("slotId") == cut["cutout"]["continues"] and "cutout" not in la
        )
        under["startMs"], under["endMs"] = cut["startMs"], cut["endMs"]
        cover = {**under, "id": "cover", "startMs": 0, "endMs": template["meta"]["durationMs"],
                 "zIndex": -1}  # fmt: skip
        template["layers"] = [cover, under, cut] + [
            la for la in template["layers"] if la["type"] == "text"
        ]
        assert plates.text_cleanup(template, 30.0) is None
        assert len(plates.plate_jobs(template, 720, 1280, 30.0)) == 1  # the cover only

    def test_white_silhouette_ranges_limit_the_matte(self, template: dict[str, Any]) -> None:
        white = plates.white_ranges(template, 30.0)
        assert white == [(37, 46)]
        graph = plates.cutouts_graph(plates.cutout_episodes(template, 30.0), white)
        assert "between(n,37,45)" in graph and "alphamerge" in graph


def test_edits_already_in_the_plate_are_undone_or_left_out(template: dict[str, Any]) -> None:
    """The plate IS the reference, so it already shows every footage edit. A negative is undone
    on the plate (and so stays checked); zoom/blur cannot be undone and are left out, counted."""
    from copycut_eval.reconstruction import strip_baked_edits
    from copycut_schema.presets import expand_presets

    hero = next(la for la in template["layers"] if la["id"] == "hero")
    hero["presets"] = [
        {"name": "negative", "fromMs": 100, "toMs": 200},
        {"name": "zoom_blur_in", "fromMs": 0, "toMs": 100},
    ]
    expand_presets(template)
    undos = plates.negative_undos(template, 720, 1280, 30.0)
    assert [(u.first, u.last) for u in undos] == [(3, 5)]  # 100-200 ms at 30 fps
    graph = plates.clean_plate_graph(
        [], None, "m.png", [*undos, plates.Undo(9, 9, *astuple(undos[0])[2:])]
    )
    assert graph.count("negate") == 1 and "between(n,3,5)+between(n,9,9)" in graph  # one per area
    project = build_recreation_project(template, REF)
    assert strip_baked_edits(project) == 1  # the zoom blur
    rebuilt = next(la for la in project["layers"] if la["id"] == "hero")
    assert [u["name"] for u in rebuilt["presets"]] == ["negative"]
    assert set(rebuilt["tracks"]) == {"invert"}
    expand_presets(project)
    assert check_project(project) == []
    hero = next(la for la in project["layers"] if la["id"] == "hero")
    hero["tracks"]["motionSmear"] = [{"tMs": 0, "v": 44}]  # a whip, already in the plate
    hero["tracks"]["smearAngle"] = [{"tMs": 0, "v": 90}]
    assert strip_baked_edits(project) == 2 and set(hero.get("tracks", {})) == {"invert"}
    hero["tracks"]["opacity"] = [{"tMs": 0, "v": 1}, {"tMs": 300, "v": 0}]  # a fade, in the plate
    cut = next(la for la in project["layers"] if "cutout" in la)
    cut["tracks"] = {"opacity": [{"tMs": 0, "v": 0.5}]}  # a cut-out reads its own alpha video
    assert strip_baked_edits(project) == 1 and set(hero.get("tracks", {})) == {"invert"}
    assert set(cut["tracks"]) == {"opacity"}
    cut["tracks"] = {"brightness": [{"tMs": 0, "v": 0}], "invert": [{"tMs": 0, "v": 1}]}
    assert plates.is_white_silhouette(cut)  # written by hand, as v13's are
    assert strip_baked_edits(project) == 0 and set(cut["tracks"]) == {"brightness", "invert"}
    leak = {"id": "leak", "type": "shape", "startMs": 0, "endMs": 500, "blend": "screen",
            "fill": {"kind": "gradient", "colors": ["#000000", "#FFE4AE"]}}  # fmt: skip
    flash = {**leak, "id": "flash", "blend": "normal", "fill": {"kind": "solid", "color": "#FFF"}}
    project["layers"] += [leak, flash]
    assert strip_baked_edits(project) == 1  # the light leak is in the plate; the flash replaces it
    assert {la["id"] for la in project["layers"]} >= {"flash"} and all(
        la["id"] != "leak" for la in project["layers"]
    )


def test_the_plate_covers_every_frame_it_holds() -> None:
    from copycut_eval.reconstruction import plate_ms

    assert plate_ms(11.466, 344, 30.0) == 11467  # v34: the stream rounds its duration down
    assert plate_ms(11.466, 344, 30.001744) == 11467  # ... and averages its rate a hair high
    assert plate_ms(10.0, 0, 30.0) == 10000  # no frame count: the stream's duration


def test_a_box_that_jumps_between_held_sizes_is_replayed_box_by_box() -> None:
    """v14's inset became full frame at 288; one crop for both stretched the inset."""
    from copycut_eval.reconstruction import split_held_boxes

    inset = {"tMs": 0, "x": 0.11, "y": 0.14, "w": 0.79, "h": 0.72, "ease": "hold"}
    full = {"tMs": 417, "x": 0, "y": 0, "w": 1, "h": 1}
    layer = {"id": "bridge", "type": "video_region", "startMs": 11583, "endMs": 12542,
             "geometry": {"keyframes": [inset, full]},
             "slot": {"slotId": "bridge", "signature": {}, "source": None}}  # fmt: skip
    parts = split_held_boxes([layer])
    assert [(p["startMs"], p["endMs"]) for p in parts] == [(11583, 12000), (12000, 12542)]
    assert [p["geometry"]["keyframes"][0]["w"] for p in parts] == [0.79, 1]
    moving = {**layer, "geometry": {"keyframes": [{**inset, "ease": "linear"}, full]}}
    assert split_held_boxes([moving]) == [moving]  # a moving box keeps one layer
    band = {"tMs": 0, "x": 0, "y": 0.34, "w": 1, "h": 0.33, "ease": "hold"}
    opened = {"tMs": 200, "x": 0, "y": 0, "w": 1, "h": 1, "ease": "hold"}
    masked = {**layer, "mask": {"keyframes": [band, opened, {**inset, "tMs": 417}]}}
    first, second = split_held_boxes([masked])  # v26: the band opens, then the box shrinks
    assert [k["tMs"] for k in first["mask"]["keyframes"]] == [0, 200]
    assert second["mask"]["keyframes"] == [{**inset, "tMs": 0}]
    cut = {"id": "c", "type": "video_region", "startMs": 11583, "endMs": 11900,
           "geometry": {"keyframes": [{**full, "tMs": 0}]},
           "cutout": {"subject": "person", "continues": "bridge"},
           "slot": {"slotId": "c", "signature": {}, "source": None}}  # fmt: skip
    first, _, _ = split_held_boxes([masked, cut])  # a cut-out inside the first box: split
    assert first["slot"]["slotId"] == "bridge"
    late = {**cut, "endMs": 12100}
    assert split_held_boxes([masked, late])[0] is masked  # it reaches the second box: kept
