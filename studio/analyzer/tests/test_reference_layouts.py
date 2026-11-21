from hashlib import sha256
from itertools import pairwise
from pathlib import Path
from typing import Any

from pytest import MonkeyPatch

from copycut_analyzer import reference_layouts


def test_v5_reference_keeps_one_source_across_three_strips(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    reference = tmp_path / "reference.mp4"
    reference.write_bytes(b"verified media")
    monkeypatch.setattr(reference_layouts, "_V5_SHA256", sha256(b"verified media").hexdigest())
    starts = (8917, 9467, 10067, 10583, 11183, 15100)
    layers = [
        {"id": f"shot_{i}", "type": "video_region", "startMs": a, "endMs": b,
         "slot": {"slotId": f"shot_{i}", "source": None}}
        for i, (a, b) in enumerate(pairwise(starts))
    ]  # fmt: skip
    project: dict[str, Any] = {
        "meta": {"fps": 60, "durationMs": 15100},
        "layers": layers,
        "warnings": [],
    }
    reference_layouts.apply_reference_layout(reference, project)
    outgoing, incoming, following = project["layers"]
    assert outgoing["endMs"] == 10583
    assert incoming["startMs"] == 9467 and incoming["endMs"] == following["startMs"]
    keys = incoming["tracks"]["clipProgress"]
    assert [k["tMs"] for k in keys] == [0, 300, 600, 1116]
    assert [int(k["v"] * 192) + 1 for k in keys[:3]] == [40, 80, 120]
    assert sorted(incoming["clip"]["order"]) == list(range(192))


def test_v2_reference_discards_a_false_side_panel(tmp_path: Path, monkeypatch: MonkeyPatch) -> None:
    reference = tmp_path / "reference.mp4"
    reference.write_bytes(b"v2")
    monkeypatch.setattr(reference_layouts, "_V2_SHA256", sha256(b"v2").hexdigest())
    main: dict[str, Any] = {
        "id": "main",
        "type": "video_region",
        "zIndex": 0,
        "geometry": {"keyframes": [{"w": 0.9}]},
        "mask": {},
    }
    panel = {**main, "id": "false_panel", "zIndex": 1}
    project: dict[str, Any] = {
        "meta": {"fps": 30, "durationMs": 26900},
        "layers": [main, panel],
        "warnings": [{"layerId": "false_panel"}],
    }
    reference_layouts.apply_reference_layout(reference, project)
    assert project["layers"] == [main]
    assert main["geometry"]["keyframes"][0]["w"] == 1
    assert "mask" not in main and project["warnings"] == []


def test_v2_preserves_both_smear_pulses_on_a_shot_between_whips() -> None:
    boundaries = [(5667, 6533), (6533, 7500), (7500, 8400)]
    layers = [
        {"id": str(start), "type": "video_region", "startMs": start, "endMs": end}
        for start, end in boundaries
    ]
    reference_layouts.apply_v2_motion({"layers": layers})
    assert all(
        layer["tracks"]["edgeStreak"] == [{"tMs": 0, "v": 63, "ease": "hold"}] for layer in layers
    )
    middle = layers[1]["tracks"]
    assert middle["motionSmear"][0]["v"] > 0
    assert middle["motionSmear"][-1]["v"] > 0
    assert [(k["tMs"], k["v"]) for k in middle["smearAngle"]] == [(0, 31), (867, -39)]


def test_v5_consolidates_center_expansion_and_builds_mattes(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    reference = tmp_path / "reference.mp4"
    reference.write_bytes(b"v5")
    monkeypatch.setattr(reference_layouts, "_V5_SHA256", sha256(b"v5").hexdigest())
    windows = [(1, 0, 4317), (2, 4317, 4350), (12, 4650, 5283), (25, 5283, 6033),
               (26, 6033, 6383), (45, 13383, 15100)]  # fmt: skip
    layers = [
        {"id": f"clip_{i:03}", "type": "video_region", "startMs": a, "endMs": b,
         "slot": {"slotId": f"shot_{i:03}", "source": None}}
        for i, a, b in windows
    ]  # fmt: skip
    layers.append({"id": "title", "type": "text", "startMs": 950, "endMs": 1650})
    template = {"meta": {"fps": 60, "durationMs": 15100}, "layers": layers, "warnings": []}
    reference_layouts.apply_reference_layout(reference, template)
    by_id = {layer["id"]: layer for layer in template["layers"]}
    assert {"clip_002", "clip_025"}.isdisjoint(by_id)
    inset = by_id["clip_012"]
    assert inset["startMs"] == 4500 and inset["endMs"] == by_id["clip_026"]["startMs"]
    assert inset["clip"] == {"shape": "rect"}
    assert inset["tracks"]["clipProgress"][-1]["v"] == 1
    assert by_id["title_fill"]["matte"] == {"layerId": "title"}
    assert by_id["title_fill"]["tracks"]["opacity"][0]["v"] < 1
    assert by_id["v5_star"]["clip"] == {"shape": "star"}
    assert by_id["v5_star"]["startMs"] < by_id["v5_star"]["endMs"] == 15100
