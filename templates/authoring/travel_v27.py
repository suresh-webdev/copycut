"""V27 caption-led road sequence, measured background cuts and word changes at 30 fps."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from same_clip import apply as apply_same_clip
from travel_v10 import ms, video

from copycut_schema import validate_project

END_FRAME = 699
# The passing vehicle at frame 170 occludes a single continuously moving road shot.
SHOTS = (
    (0, "opening_drive", "scenery", "cool", "opener"),
    (284, "window_view", "scenery", "dark", "transition"),
    (317, "snow_ridge", "scenery", "cool", "establishing"),
    (330, "snow_ridge_past_trees", "scenery", "cool", "establishing"),  # a jump on in the clip
    (344, "glacier", "scenery", "cool", "establishing"),
    (357, "golden_woods", "scenery", "warm", "establishing"),
    (371, "woodland_creek", "scenery", "warm", "establishing"),
    (383, "running_water", "scenery", "cool", "detail"),
    (397, "forest_ridge", "scenery", "cool", "establishing"),
    (410, "hillside_highway", "vehicle", "bright", "transition"),
    (423, "green_peaks", "scenery", "cool", "establishing"),
    (437, "lake_from_road", "scenery", "warm", "establishing"),
    (450, "evergreen_valley", "scenery", "cool", "establishing"),
    (463, "road_through_valley", "scenery", "warm", "transition"),
    (477, "waterside_road", "scenery", "cool", "establishing"),
    (490, "bend_in_river", "scenery", "cool", "establishing"),
    (503, "golden_meadow", "scenery", "warm", "establishing"),
    (516, "peak_detail", "scenery", "cool", "detail"),
    (530, "autumn_foothills", "scenery", "warm", "establishing"),
    (557, "trees_passing", "scenery", "warm", "transition"),
    (569, "alpine_basin", "scenery", "cool", "establishing"),
    (583, "wetland", "scenery", "muted", "establishing"),
    (596, "mountain_through_glass", "scenery", "cool", "establishing"),
    (610, "snow_pass", "scenery", "bright", "establishing"),
    (623, "mountains_and_forest", "scenery", "warm", "establishing"),
    (636, "forest_return", "scenery", "warm", "establishing"),
    (650, "road_reprise", "scenery", "cool", "transition"),
    (663, "lake_guardrail", "scenery", "cool", "establishing"),
    (676, "meadow_closer", "scenery", "warm", "closer"),
)
INTRO_WORDS = (
    (0, 23, "WAIT"),
    (23, 35, "WHAT'S"),
    (35, 40, "THAT"),
    (40, 51, "SONG"),
    (51, 58, "THAT"),
    (58, 68, "GOES"),
    (68, 96, "LIKE"),
)
# The narration uses new editable travel copy on the measured word cue windows.
STORY_WORDS = (
    (282, 310, "WE"),
    (310, 346, "LEFT"),
    (346, 361, "THE"),
    (361, 390, "TOWN"),
    (393, 414, "BEFORE"),
    (414, 420, "DAWN"),
    (420, 442, "THEN"),
    (442, 448, "I"),
    (448, 458, "TOOK"),
    (458, 468, "THE"),
    (468, 478, "ROAD"),
    (478, 488, "FAR"),
    (488, 494, "FROM"),
    (494, 501, "THE"),
    (501, 515, "CITY"),
    (515, 525, "I"),
    (525, 568, "WOKE"),
    (568, 602, "EARLY"),
    (608, 623, "WALKED"),
    (623, 632, "THE"),
    (632, 644, "TRAILS"),
    (644, 658, "I"),
    (658, 671, "USED"),
    (671, 681, "TO"),
    (681, 698, "KNOW"),
)
BEATS = (
    64,
    482,
    935,
    1387,
    1956,
    2339,
    2757,
    3164,
    3558,
    4011,
    4406,
    4789,
    5149,
    5555,
    5973,
    6473,
    6995,
    7448,
    7889,
    8319,
    8737,
    9201,
    9677,
    10106,
    10536,
    10989,
    11442,
    11871,
    12312,
    12754,
    13195,
    13636,
    14089,
    14530,
    14959,
    15401,
    15853,
    16341,
    16782,
    17200,
    17630,
    18083,
    18524,
    18953,
    19406,
    19859,
    20300,
    20741,
    21171,
    21612,
    22053,
    22494,
    22936,
)


def caption(index: int, start: int, end: int, text: str) -> dict[str, Any]:
    # Every word shows the negative of the picture under it (salmon over the teal hills, white
    # over dark trees, dark over snow): white letters in a difference blend.
    return {
        "id": f"word_{index:02d}", "type": "text", "text": text, "editable": True,
        "startMs": ms(start), "endMs": ms(end), "zIndex": 10, "blend": "difference",
        "position": {"x": 0.50, "y": 0.483},
        "style": {"sizeRel": 0.147, "weight": 500, "fontFamily": "Arial",
                  "color": "#FFFFFF", "letterSpacing": 0.025, "align": "center"},
    }  # fmt: skip


def pass_by(
    name: str, start: int, end: int, colors: tuple[str, str], opacity: list[tuple[int, float]]
) -> dict[str, Any]:
    duration = ms(end) - ms(start)
    return {
        "id": name, "type": "shape", "startMs": ms(start), "endMs": ms(end), "zIndex": 4,
        "fill": {"kind": "gradient", "colors": list(colors), "angle": 0},
        "clip": {"shape": "rect", "dir": "right"},
        "tracks": {
            "clipProgress": [{"tMs": 0, "v": 0.32}, {"tMs": min(66, duration), "v": 1}],
            "opacity": [{"tMs": ms(frame) - ms(start), "v": amount} for frame, amount in opacity],
        },
    }  # fmt: skip


def template() -> dict[str, Any]:
    layers = []
    bounds = [shot[0] for shot in SHOTS[1:]] + [END_FRAME - 1]
    for (start, name, subject, mood, role), end in zip(SHOTS, bounds, strict=True):
        layer = video(name, start, end, "wide", subject, mood, role)
        if start == 0:
            layer["tracks"] = {
                "brightness": [
                    {"tMs": 0, "v": 1, "ease": "hold"},
                    {"tMs": ms(182), "v": 1.20},
                    {"tMs": ms(204), "v": 1},
                ]
            }
        layers.append(layer)
    layers.extend([
        pass_by("oncoming_vehicle", 170, 183, ("#123954", "#060F20"),
                [(170, 0.85), (172, 0.96), (180, 0.93), (183, 0)]),
        pass_by("orange_reflection", 599, 607, ("#ED9C75", "#9D3731"),
                [(599, 0.3), (602, 0.88), (603, 0.33), (607, 0)]),
    ])  # fmt: skip
    layers.extend(
        caption(index, start, end, text)
        for index, (start, end, text) in enumerate((*INTRO_WORDS, *STORY_WORDS), 1)
    )
    return {
        "schemaVersion": "1.1", "id": "travel_v27", "kind": "template",
        "meta": {"title": "The mountain road", "durationMs": ms(END_FRAME), "fps": 30,
                 "width": 1914, "height": 1080, "styleFamily": "word-timed-road-trip"},
        "background": {"type": "solid", "color": "#000000"},
        "provenance": {"createdBy": "hand"},
        "assets": [], "layers": layers,
        "warnings": [
            {"code": "UNSUPPORTED_EFFECT", "layerId": "oncoming_vehicle",
             "message": "The natural vehicle occlusion and reflection use timed gradient shapes."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "word_08",
             "message": "The measured word timing uses editable travel copy. Background-dependent "
                        "letter inversion uses color approximations."},
        ],
        "music": {"assetId": None, "beatsMs": list(BEATS), "bpm": 137.08, "sections": [
            {"name": "The road", "startMs": 0},
            {"name": "Mountains, forest and water", "startMs": ms(284)},
            {"name": "Return through the valley", "startMs": ms(596)},
        ]},
    }  # fmt: skip


if __name__ == "__main__":
    document = template()
    apply_same_clip(document, "travel_v27")
    validate_project(document)
    output = Path(__file__).parents[1] / "travel_v27.json"
    output.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
