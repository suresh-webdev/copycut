import io
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import torch

from copycut_footage.assign import Candidate, SlotSpec, assign
from copycut_footage.camera import CameraTrack, stabilize
from copycut_footage.candidates import Shot, Window
from copycut_footage.config import MatchConfig
from copycut_footage.content import FrameEmbs, PictureInterest, PictureScore
from copycut_footage.describe import Box, Description
from copycut_footage.features import FrameFeat, camera_features
from copycut_footage.fill import (
    FootageAsset,
    continue_adjacent_shots,
    fill_project,
    preroll_warm_flashes,
)
from copycut_footage.fit import framing_fit
from copycut_footage.scoring import WindowStats
from copycut_footage.selection import build_candidates
from copycut_footage.story import cluster_scenes

CFG = MatchConfig.load()


def frame(time: int, dx: float = 0, shake: float = 0) -> FrameFeat:
    return FrameFeat(time, 115, 10, 0, 2, 28, 0, dx, 0, shake, 5)


def test_a_flash_is_not_judged_on_its_look() -> None:
    seen, other = torch.tensor([1.0, 0.0]), torch.tensor([0.0, 1.0])
    stats = WindowStats(luma=120.0, sat=50.0, warmth=0.0, blur=2.0, motion=0.5, motion_spread=0.0)

    def flagged(length: int) -> bool:
        layer = {
            "id": "a",
            "type": "video_region",
            "startMs": 0,
            "endMs": length,
            "geometry": {"keyframes": [{"w": 1, "h": 1, "x": 0, "y": 0}]},
            "slot": {"slotId": "s", "signature": {}, "source": None},
        }
        meta = {"width": 1080, "height": 1920, "durationMs": length}
        project = {"id": "tmpl", "provenance": {}, "meta": meta, "layers": [layer]}
        pick = Candidate(Window("clip", 0, length), 0.9, stats, look=other)
        assets = [FootageAsset("clip", 5000, 1920, 1080, 30, "clip.mp4")]
        filled, _ = fill_project(project, assets, {"s": pick}, CFG, refs={"s_mid": seen})
        return any(w["message"].startswith("Not suitable video") for w in filled["warnings"])

    assert flagged(CFG.unjudged_ms) and not flagged(CFG.unjudged_ms - 1)


def test_phase_correlation_separates_pan_and_subject_motion() -> None:
    img = np.random.default_rng(6).integers(20, 230, size=(80, 120), dtype=np.uint8)
    stream = io.BytesIO(
        b"YUV4MPEG2 W120 H80\n"
        + b"".join(b"FRAME\n" + np.roll(img, 3 * i, axis=1).tobytes() for i in range(9))
    )
    result = camera_features(stream, [frame(i * 100) for i in range(9)], [], 10, 500)
    assert result[3].cam_dx == pytest.approx(3 / 120, abs=0.0002)
    assert result[3].subject_motion == pytest.approx(0)
    assert result[3].shake is not None and result[3].shake < 0.1
    camera = CameraTrack(result, 1.5).window(100, 800)
    assert camera.pan({"dir": "left"}, CFG)
    assert not camera.pan({"dir": "right"}, CFG)


def test_static_crop_compensates_the_path_and_obeys_zoom_budget() -> None:
    frames = [frame(i * 100, 0.01 * (-1) ** i, 3) for i in range(11)]
    camera = CameraTrack(frames, 16 / 9).window(55, 945)
    geo = {"keyframes": [{"w": 1, "h": 1}]}
    track = stabilize(camera, "static", None, geo, (1080, 1920), (3840, 2160), CFG)
    assert track is not None and track.zoom == pytest.approx(1)
    assert np.ptp(camera.path - track.offsets, axis=0).max() == pytest.approx(0)
    assert [k["tMs"] for k in track.to_json()["keyframes"]][:: len(track.times) - 1] == [0, 890]
    assert stabilize(camera, "static", None, geo, (1080, 1920), (500, 800), CFG) is None


def test_static_gate_prefers_stable_clips_and_warns_on_fallback() -> None:
    layer = {
        "id": "a",
        "type": "video_region",
        "startMs": 0,
        "endMs": 800,
        "geometry": {"keyframes": [{"w": 1, "h": 1, "x": 0, "y": 0}]},
        "slot": {"slotId": "s", "signature": {"motion": {"type": "static"}}, "source": None},
    }
    project = {
        "id": "tmpl",
        "provenance": {},
        "meta": {"width": 1080, "height": 1920, "durationMs": 800},
        "layers": [layer],
    }
    shirts = {
        "still": [frame(i * 100) for i in range(15)],
        "move": [frame(i * 100, 0.06, 3) for i in range(15)],
    }
    aspects = dict.fromkeys(shirts, 16 / 9)
    shots = [Shot(key, 0, 1400) for key in shirts]
    _, passing = build_candidates(project, shots, shirts, CFG, aspects=aspects)
    assert {c.window.asset_id for c in passing["s"]} == {"still"}
    _, fallback = build_candidates(project, shots[1:], shirts, CFG, aspects=aspects)
    picked = fallback["s"][0]
    assert picked.motion_mismatch and "Hold the phone still" in picked.motion_mismatch
    assets = [FootageAsset("move", 1400, 1920, 1080, 30, "move.mp4")]
    filled, _ = fill_project(project, assets, {"s": picked}, CFG)
    assert (
        next(w for w in filled["warnings"] if w["code"] == "FOOTAGE_WEAK")["message"]
        == picked.motion_mismatch
    )


def test_reference_relation_can_outweigh_an_individually_better_shot() -> None:
    stats = WindowStats(100, 0, 0, 0, 0, 0)
    same, different = torch.tensor([1.0, 0.0]), torch.tensor([0.0, 1.0])
    a = Candidate(Window("a", 0, 500), 0.8, stats, end_look=same)
    b = Candidate(Window("b", 0, 500), 0.9, stats, start_look=different)
    c = Candidate(Window("c", 0, 500), 0.7, stats, start_look=same)
    slots = [
        SlotSpec("a", 500, section=0),
        SlotSpec("b", 500, 500, section=0, previous="a", reference_relation=1.0),
    ]
    options = {"a": [a], "b": [b, c]}
    assert assign(slots, options, CFG)["b"] is c
    assert assign(slots, options, replace(CFG, penalty_relation=0))["b"] is b


def test_scene_clusters_join_nearby_material_and_preserve_capture_order() -> None:
    lake, town = torch.tensor([1.0, 0.0]), torch.tensor([0.0, 1.0])
    scenes = cluster_scenes(
        [Shot(s, 0, 2000) for s in "abc"],
        {"a": [(0, lake)], "b": [(0, lake)], "c": [(0, town)]},
        {"a": 0, "b": 1, "c": 2},
        CFG,
    )
    assert scenes.at("a", 1500) == scenes.at("b", 500) == 0
    assert scenes.at("c", 500) == 1


def test_picture_prompts_and_cropped_people() -> None:
    path = Path(__file__).parents[1] / "src/copycut_footage/interest_prompts.npz"
    prompts = PictureInterest(path, CFG.visual_margin)
    scores = prompts.scores([(0, prompts.positive[0]), (100, prompts.negative[0])])
    assert scores == [(0, 1.0), (100, 0.0)]
    desc = [Description(0, "", [Box("person", 0.05, 0.2, 0.45, 0.8)])]
    args: tuple[Any, ...] = (desc, CFG.labels, CFG.subject_edge, 0.6, 1, 2, None, None, 0)
    assert framing_fit("wide", *args) == 0.0
    assert framing_fit("close", *args) is None


def test_wide_bookend_prefers_an_establishing_shot_and_penalizes_an_obstruction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def picture_scores(_self: PictureInterest, frames: FrameEmbs) -> list[PictureScore]:
        return [PictureScore(t, float(v[0]), float(v[1]), float(v[2])) for t, v in frames]

    monkeypatch.setattr(PictureInterest, "frame_scores", picture_scores)
    layer = {
        "id": "a",
        "type": "video_region",
        "startMs": 0,
        "endMs": 4000,
        "geometry": {"keyframes": [{"w": 1, "h": 1, "x": 0, "y": 0}]},
        "slot": {"slotId": "s", "signature": {"shotType": "wide"}},
    }
    project = {
        "meta": {"width": 1080, "height": 1920, "durationMs": 4000},
        "layers": [layer],
    }
    times = [0, 1000, 2000, 3000, 4000]
    embeddings = {
        "wide": [(t, torch.tensor([0.6, 0.02, -0.02])) for t in times],
        "tight": [(t, torch.tensor([0.9, -0.01, -0.02])) for t in times],
        "blocked": [(t, torch.tensor([0.9, 0.02, 0.02 if t == 1000 else -0.02])) for t in times],
    }
    frames = {asset: [frame(i * 100) for i in range(43)] for asset in embeddings}
    shots = [Shot(asset, 0, 4200) for asset in embeddings]

    def candidates(available: list[Shot]) -> dict[str, float]:
        _, result = build_candidates(project, available, frames, CFG, embeddings=embeddings)
        return {c.window.asset_id: c.score for c in result["s"]}

    assert set(candidates(shots)) == {"wide"}
    embeddings["filler"] = [(t, torch.tensor([0.1, 0.02, -0.02])) for t in times]
    frames["filler"] = frames["wide"]
    assert candidates([Shot("filler", 0, 4200)]) == {}
    fallback = candidates(shots[1:])
    assert fallback["tight"] > fallback["blocked"]
    layer["slot"]["signature"]["shotType"] = "close"
    assert set(candidates(shots)) == {"wide", "tight", "blocked"}


def test_section_prefers_existing_scenes_but_can_choose_a_stronger_new_shot() -> None:
    stats = WindowStats(100, 0, 0, 0, 0, 0)
    first = Candidate(Window("first", 0, 500), 0.8, stats, scene=0)
    same_scene = Candidate(Window("near", 0, 500), 0.4, stats, scene=0)
    different = Candidate(Window("other", 0, 500), 0.95, stats, scene=1)
    later = Candidate(Window("new", 0, 500), 0.95, stats, scene=2)
    ids = ["a", "b", "c"]
    specs = [SlotSpec(key, 500, i * 500, section=0) for i, key in enumerate(ids)]
    options = {"a": [first], "b": [same_scene, different], "c": [later]}
    picks = assign(specs, options, replace(CFG, scene_limit=1, good=0.4))
    assert picks == {"a": first, "b": same_scene, "c": later}
    picks = assign(specs, options, replace(CFG, scene_limit=1, good=0.5, penalty_scene_limit=0.1))
    assert picks == {"a": first, "b": different, "c": later}


def test_disjoint_windows_replaying_the_same_view_search_past_the_shortlist() -> None:
    stats = WindowStats(100, 0, 0, 0, 0, 0)
    vista = torch.tensor([1.0, 0.0])
    first = Candidate(Window("camera", 0, 1000), 0.95, stats, look=vista, scene=1)
    repeated = Candidate(
        Window("camera", 8000, 9000), 0.93, stats, look=torch.tensor([0.92, 0.392]), scene=1
    )
    another_view = Candidate(
        Window("camera", 13000, 14000), 0.87, stats, look=torch.tensor([0.84, 0.543]), scene=1
    )
    slots = [SlotSpec("a", 1000, 0, section=1), SlotSpec("b", 1000, 3000, section=1)]
    options = {"a": [first], "b": [repeated, another_view]}
    cfg = replace(CFG, top_k=1, scene_run_length=1)
    assert assign(slots, options, cfg)["b"] is another_view
    assert assign(slots, {"a": [first], "b": [repeated]}, cfg)["b"] is repeated


def test_split_panels_require_related_views_when_the_reference_pairs_them() -> None:
    stats = WindowStats(100, 0, 0, 0, 0, 0)
    view = torch.tensor([1.0, 0.0])
    left = Candidate(Window("village", 0, 500), 0.9, stats, look=view)
    right = Candidate(Window("steps", 0, 500), 0.8, stats, look=torch.tensor([0.8, 0.6]))
    car = Candidate(Window("car", 0, 500), 1.0, stats, look=torch.tensor([0.0, 1.0]))
    slots = [SlotSpec(key, 500, panel=True, reference_look=view) for key in ("a", "b")]
    assert assign(slots, {"a": [left], "b": [car, right]}, CFG)["b"] is right
    assert assign(slots, {"a": [left], "b": [car]}, CFG)["b"] is None
    slots[1] = replace(slots[1], reference_look=car.look)
    assert assign(slots, {"a": [left], "b": [car]}, CFG)["b"] is car


def test_closeup_losing_part_of_face_during_the_shot() -> None:
    desc = [
        Description(0, "", [Box("face", 0.30, 0.2, 0.45, 0.6)]),
        Description(500, "", [Box("face", 0.18, 0.2, 0.35, 0.6)]),
    ]
    assert (
        framing_fit(
            "close", desc, CFG.labels, CFG.subject_edge, CFG.face_max_share, 1, 2, None, None, 0
        )
        == 0.0
    )


def test_weak_match_is_withheld_from_both_sides_of_a_split(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("copycut_footage.selection.score_window", lambda *args: CFG.good - 0.01)
    layers = [
        {
            "id": key,
            "type": "video_region",
            "startMs": start,
            "endMs": end,
            "geometry": {"keyframes": [{"x": 1 - width, "y": 0, "w": width, "h": 1}]},
            "slot": {"slotId": key, "signature": {}},
        }
        for key, start, end, width in [
            ("solo", 0, 500, 1),
            ("base", 500, 1500, 1),
            ("strip", 600, 1400, 0.4),
        ]
    ]
    template = {"meta": {"width": 1440, "height": 1080, "durationMs": 1500}, "layers": layers}
    _, candidates = build_candidates(
        template, [Shot("a", 0, 4000)], {"a": [frame(t) for t in range(0, 4000, 100)]}, CFG
    )
    assert candidates["solo"]
    assert not candidates["base"] and not candidates["strip"]


@pytest.mark.parametrize(
    ("shot_type", "with_descriptions"),
    [("close", True), ("medium", False), ("extreme_close", True), ("extreme_close", False)],
)
def test_person_showcase_prefers_subject_evidence_over_generic_interest(
    monkeypatch: pytest.MonkeyPatch,
    shot_type: str,
    with_descriptions: bool,
) -> None:
    def picture_scores(_self: PictureInterest, frames: FrameEmbs) -> list[PictureScore]:
        return [
            PictureScore(t, float(v[0]), 0, 0, "people" if v[0] < 0.5 else "place")
            for t, v in frames
        ]

    monkeypatch.setattr(PictureInterest, "frame_scores", picture_scores)
    project = {
        "meta": {"width": 1080, "height": 1920, "durationMs": 2000},
        "layers": [
            {
                "id": "close",
                "type": "video_region",
                "startMs": 0,
                "endMs": 2000,
                "geometry": {"keyframes": [{"x": 0, "y": 0, "w": 1, "h": 1}]},
                "slot": {"slotId": "a", "signature": {"shotType": shot_type, "subject": "person"}},
            }
        ],
    }
    assets = ("vista", "person")
    shots = [Shot(asset, 0, 2300) for asset in assets]
    frames = {asset: [frame(t) for t in range(0, 2300, 100)] for asset in assets}
    embeddings = {
        asset: [(t, torch.tensor([interest])) for t in (0, 1000, 2000)]
        for asset, interest in zip(assets, (0.9, 0.1), strict=True)
    }
    descriptions = {
        "vista": [Description(1000, "A mountain valley", [])],
        "person": [Description(1000, "A person", [Box("person", 0.1, 0.15, 0.9, 0.85)])],
    }
    _, options = build_candidates(
        project, shots, frames, CFG,
        embeddings=embeddings, descriptions=descriptions if with_descriptions else {},
        aspects=dict.fromkeys(assets, 1080 / 1920),
    )  # fmt: skip
    expected = set() if shot_type == "extreme_close" and not with_descriptions else {"person"}
    assert {option.window.asset_id for option in options["a"]} == expected


def test_continuation_does_not_cross_a_source_cut() -> None:
    geometry = {"keyframes": [{"x": 0, "y": 0, "w": 1, "h": 1, "tMs": 0}]}
    previous = {
        "id": "first", "type": "video_region", "startMs": 0, "endMs": 400,
        "geometry": geometry, "slot": {"slotId": "first", "source": {
            "assetId": "video", "inMs": 1000, "outMs": 1400,
        }},
    }  # fmt: skip
    incoming = {
        "id": "incoming", "type": "video_region", "startMs": 300, "endMs": 800,
        "geometry": geometry, "slot": {"slotId": "incoming", "source": None},
    }  # fmt: skip
    project = {
        "layers": [previous, incoming], "assets": [],
        "meta": {"width": 1080, "height": 1920},
        "warnings": [{"code": "FOOTAGE_MISSING", "layerId": "incoming", "message": "Missing"}],
    }  # fmt: skip
    assert continue_adjacent_shots(project, [Shot("video", 0, 1500)]) == 0
    assert incoming["slot"]["source"] is None
    time_map = [{"tMs": 0, "v": 0}, {"tMs": 100, "v": 0.5}, {"tMs": 400, "v": 1}]
    previous["timeMap"] = time_map
    assert continue_adjacent_shots(project, [Shot("video", 0, 1800)]) == 0
    previous.pop("timeMap")
    assert continue_adjacent_shots(project, [Shot("video", 0, 1800)]) == 1
    assert incoming["slot"]["source"] == {"assetId": "video", "inMs": 1300, "outMs": 1800}
    assert [warning["code"] for warning in project["warnings"]] == ["EDIT_ADAPTED"]


def test_flash_uses_incoming_preroll_only_with_a_continuous_handle() -> None:
    flash = {
        "id": "warm_flash_1", "type": "shape", "startMs": 100, "endMs": 500,
        "tracks": {"opacity": [{"tMs": 0, "v": 1, "ease": "hold"}, {"tMs": 200, "v": 1}]},
    }  # fmt: skip
    incoming = {
        "id": "incoming", "type": "video_region", "startMs": 300, "endMs": 700,
        "geometry": {"keyframes": [{"x": 0, "y": 0, "w": 1, "h": 1}]},
        "slot": {"slotId": "s", "signature": {}, "source": {
            "assetId": "video", "inMs": 500, "outMs": 900,
        }},
    }  # fmt: skip
    project = {"layers": [flash, incoming]}
    assert preroll_warm_flashes(project, [Shot("video", 400, 1000)]) == 0
    assert flash["tracks"]["opacity"][0]["v"] == 1
    assert preroll_warm_flashes(project, [Shot("video", 300, 1000)]) == 1
    assert incoming["startMs"] == 100
    assert incoming["slot"]["source"] == {"assetId": "video", "inMs": 300, "outMs": 900}
    assert flash["tracks"]["opacity"][0]["v"] == 0.35
    assert flash["tracks"]["opacity"][1]["v"] == 0.85


def test_editorial_bins_distinguish_destination_coverage_from_water_texture() -> None:
    from copycut_footage.bins import footage_bin, preferred_bins, window_bin

    tide = footage_bin(
        Description(0, "light and ripples on the surface of the water", []), CFG.labels
    )
    coast = footage_bin(
        Description(100, "sea beneath hills and sky on the horizon", []), CFG.labels
    )
    assert tide == "texture"
    assert coast == "place"
    assert window_bin([tide, coast, coast]) in preferred_bins(
        "scenery", "wide", "closer", False, "hold"
    )
    assert preferred_bins("person", "medium", "opener", False, "beat") == {"people", "action"}


def test_headless_foreground_torso_cannot_fill_a_main_slot() -> None:
    cut_off = Description(0, "a man in a green shirt", [Box("man", 0, 0, 0.55, 0.9)])
    intact = Description(
        0,
        "a man in a green shirt",
        [Box("man", 0, 0, 0.55, 0.9), Box("face", 0.16, 0.07, 0.31, 0.29)],
    )
    assert framing_fit("medium", [cut_off], CFG.labels, 0.015, 0.6, 1, 1, None, None, 0) == 0
    assert framing_fit("medium", [intact], CFG.labels, 0.015, 0.6, 1, 1, None, None, 0) == 1


def test_recent_takes_make_room_for_destination_coverage() -> None:
    stats = WindowStats(100, 0, 0, 0, 0, 0)
    slots = [SlotSpec(str(i), 700, i * 700, section=0) for i in range(3)]
    swimmers = [
        Candidate(Window("swim", i * 4000, i * 4000 + 700), 0.8, stats, editorial_bin="action")
        for i in range(3)
    ]
    coast = Candidate(Window("coast", 0, 700), 0.72, stats, editorial_bin="place")
    picks = assign(slots, {"0": [swimmers[0]], "1": [swimmers[1]], "2": [swimmers[2], coast]}, CFG)
    assert picks["2"] is coast


def test_travel_closer_prefers_a_destination_view_when_available() -> None:
    template = {
        "meta": {"width": 1920, "height": 1080, "durationMs": 4500},
        "layers": [
            {
                "id": "final",
                "type": "video_region",
                "startMs": 2700,
                "endMs": 4500,
                "geometry": {"keyframes": [{"w": 1, "h": 1, "x": 0, "y": 0}]},
                "slot": {
                    "slotId": "final",
                    "signature": {"subject": "person", "shotType": "medium"},
                },
            }
        ],
    }
    frames = {key: [frame(t) for t in range(0, 2400, 100)] for key in ("coast", "traveler")}
    descriptions = {
        "coast": [Description(1000, "a wide view of the mountains and the coast", [])],
        "traveler": [Description(1000, "a man laughing", [Box("man", 0.2, 0.2, 0.7, 0.8)])],
    }
    _, options = build_candidates(
        template,
        [Shot(key, 0, 2300) for key in frames],
        frames,
        CFG,
        descriptions=descriptions,
        aspects=dict.fromkeys(frames, 16 / 9),
    )
    assert {candidate.window.asset_id for candidate in options["final"]} == {"coast"}
