"""V16 coastal edit with rapid type changes and measured vertical shutters."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from same_clip import apply as apply_same_clip
from text_fits import apply as apply_text_fits
from travel_v6 import title
from travel_v10 import ms, video

from copycut_schema import validate_project

END = 705
YELLOW = "#FFCB23"
SHOTS = (
    (0, "beach_preview", "wide", "scenery", "cool", "opener"),
    (4, "palms_preview", "wide", "scenery", "warm", "transition"),
    (9, "quiet_coast_preview", "wide", "scenery", "cool", "transition"),
    (14, "walkers_on_beach_preview", "wide", "people", "bright", "transition"),
    (19, "distant_bathers_preview", "wide", "people", "cool", "transition"),
    (23, "traveler_preview", "medium", "person", "bright", "people"),
    (28, "swimmers_preview", "wide", "people", "cool", "transition"),
    (31, "local_snack_preview", "detail", "food", "warm", "detail"),
    (35, "woods_to_beach_preview", "wide", "scenery", "cool", "transition"),
    (39, "beach_promenade_preview", "wide", "scenery", "bright", "transition"),
    (44, "sunset_sky_preview", "extreme_wide", "scenery", "warm", "transition"),
    (51, "pines_on_shore_preview", "wide", "scenery", "warm", "transition"),
    (56, "traveler_on_shore_preview", "medium", "person", "cool", "people"),
    (62, "boat_at_dusk_preview", "wide", "scenery", "muted", "establishing"),
    (69, "sunset_title_hold", "extreme_wide", "scenery", "warm", "establishing"),
    (251, "coastal_road_shutter", "wide", "scenery", "bright", "transition"),
    (254, "traveler_shutter", "medium", "person", "bright", "people"),
    (259, "waves_at_feet_shutter", "detail", "scenery", "cool", "detail"),
    (262, "food_at_beach_shutter", "detail", "food", "warm", "detail"),
    (267, "traveler_from_behind_shutter", "wide", "person", "cool", "people"),
    (271, "pine_over_surf_shutter", "wide", "scenery", "cool", "transition"),
    (275, "cliff_road_shutter", "wide", "vehicle", "warm", "action"),
    (279, "boarding_boat_shutter", "wide", "people", "cool", "action"),
    (283, "bay_from_boat_shutter", "wide", "scenery", "cool", "transition"),
    (286, "boat_wake_shutter", "wide", "scenery", "cool", "detail"),
    (291, "cloudy_coast_shutter", "wide", "scenery", "muted", "transition"),
    (294, "shoreline_dusk_shutter", "wide", "scenery", "warm", "transition"),
    (299, "lodge_at_dusk_shutter", "wide", "scenery", "dark", "transition"),
    (303, "twilight_sky_shutter", "wide", "scenery", "warm", "transition"),
    (306, "dusk_tree_shutter", "wide", "scenery", "dark", "transition"),
    (309, "lights_across_water_shutter", "wide", "scenery", "dark", "transition"),
    (313, "tree_canopy_shutter", "wide", "scenery", "cool", "transition"),
    (316, "shutter_line_hold", "wide", "scenery", "dark", "transition"),
    (331, "morning_coast", "wide", "scenery", "cool", "establishing"),
    (353, "surf_and_bathers", "wide", "people", "cool", "action"),
    (371, "palms_at_the_beach", "wide", "scenery", "warm", "establishing"),
    (390, "boat_landing", "wide", "vehicle", "cool", "action"),
    (409, "local_meal", "detail", "food", "warm", "detail"),
    (426, "hillside_travel", "wide", "scenery", "bright", "transition"),
    (444, "path_to_water", "wide", "scenery", "muted", "establishing"),
    (462, "inlet_at_sunset", "extreme_wide", "scenery", "warm", "establishing"),
    (481, "ferry_bay", "wide", "scenery", "cool", "transition"),
    (499, "swimmers_at_break", "wide", "people", "cool", "action"),
    (517, "palm_silhouettes", "wide", "scenery", "warm", "establishing"),
    (535, "wake_and_shore", "wide", "scenery", "cool", "action"),
    (557, "dusk_walkers", "wide", "people", "muted", "people"),
    (580, "light_above_trees", "wide", "scenery", "dark", "detail"),
    (604, "water_through_pines", "wide", "scenery", "cool", "establishing"),
    (621, "nightfall", "extreme_wide", "scenery", "dark", "establishing"),
    (639, "boat_in_last_light", "extreme_wide", "scenery", "warm", "establishing"),
    (658, "hanging_lights_closer", "detail", "object", "warm", "closer"),
)

FONT_CHANGES = (
    (158, "KONKAN", "Impact", 700),
    (162, "Konkan", "Georgia", 400),
    (166, "Konkan", "Arial", 400),
    (170, "Konkan", "Trebuchet MS", 400),
    (174, "konkan", "Chalkboard SE", 700),
    (178, "Konkan", "Arial Black", 900),
    (182, "KONKAN", "Impact", 400),
    (186, "KONKAN", "Arial Black", 900),
    (190, "Konkan", "Snell Roundhand", 600),
    (194, "Konkan", "Georgia", 400),
    (198, "KONKAN", "Impact", 700),
    (203, "Konkan", "Georgia", 400),
    (206, "Konkan", "Arial", 400),
    (214, "KONKAN", "Avenir Next", 300),
    (218, "KONKAN", "Marker Felt", 900),
    (222, "Konkan", "Trebuchet MS", 400),
    (226, "KONKAN", "Arial Black", 900),
    (230, "KONKAN", "Impact", 700),
    (235, "Konkan", "Arial", 400),
    (239, "Konkan", "Georgia", 900),
    (243, "Konkan", "Impact", 900),
    (247, "Konkan", "Georgia", 400),
    (251, "Konkan", "Arial", 400),
    (254, "KONKAN", "Impact", 700),
    (259, "Konkan", "Georgia", 400),
    (262, "Konkan", "Georgia", 900),
    (267, "Konkan", "Impact", 900),
    (271, "KONKAN", "Arial Black", 900),
    (275, "Konkan", "Marker Felt", 900),
    (279, "Konkan", "Times New Roman", 700),
    (283, "Konkan", "Georgia", 400),
    (291, "Konkan", "Arial", 400),
    (294, "Konkan", "Snell Roundhand", 700),
    (299, "Konkan", "Georgia", 400),
    (303, "Konkan", "Trebuchet MS", 400),
    (306, "KONKAN", "Impact", 700),
    (309, "Konkan", "Arial Black", 900),
    (313, "Konkan", "Georgia", 700),
)


def shutter(layer: dict[str, Any], start: int, points: tuple[tuple[int, float], ...]) -> None:
    layer["mask"] = {"keyframes": [
        {"tMs": ms(frame) - ms(start), "x": 0, "y": (1 - height) / 2,
         "w": 1, "h": height, "ease": "linear"}
        for frame, height in points
    ]}  # fmt: skip


def shutter_height(frame: int) -> float:
    return max(0.02, 1 - (frame - 251) * 0.01475)


def template() -> dict[str, Any]:
    layers = []
    for (start, name, shot, subject, mood, role), end in zip(
        SHOTS, [row[0] for row in SHOTS[1:]] + [END], strict=True
    ):
        layer = video(name, start, end, shot, subject, mood, role)
        if 251 <= start < 316:
            shutter(layer, start, ((start, shutter_height(start)), (end, shutter_height(end))))
        if name == "shutter_line_hold":
            shutter(layer, start, ((316, 0.04), (317, 0.02)))
            layer["timeMap"] = [{"tMs": 0, "v": 0}, {"tMs": ms(end) - ms(start), "v": 0}]
        if name == "hanging_lights_closer":
            shutter(layer, start, ((658, 1), (684, 1), (704, 0.014), (705, 0.005)))
        layers.append(layer)
    layers.append(title("welcome", 69, 316, "Welcome to", "#FCF6E8", 0.060, "Georgia", y=0.38))
    for (start, words, font, weight), end in zip(
        FONT_CHANGES, [cue[0] for cue in FONT_CHANGES[1:]] + [316], strict=True
    ):
        letter = title(f"place_{start}", start, end, words, YELLOW, 0.18, font, weight)
        if font == "Georgia" and weight == 900:
            letter["style"]["italic"] = True
        layers.append(letter)
    return {
        "schemaVersion": "1.1", "id": "travel_v16", "kind": "template",
        "meta": {"title": "A weekend on the coast", "durationMs": ms(END), "fps": 30,
                 "width": 1920, "height": 1080, "styleFamily": "coast-kinetic-type"},
        "background": {"type": "solid", "color": "#000000"},
        "provenance": {"createdBy": "hand"},
        "assets": [], "layers": layers,
        "warnings": [
            {"code": "FONT_APPROXIMATED", "layerId": "place_158",
             "message": "Type changes are timed. Faces and widths approximate the source type."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "shutter_line_hold",
             "message": "The final line of the title sequence uses a level vertical shutter."},
        ],
        "music": {"assetId": None, "beatsMs": []},
    }  # fmt: skip


if __name__ == "__main__":
    doc = template()
    apply_text_fits(doc, "travel_v16")
    apply_same_clip(doc, "travel_v16")
    validate_project(doc)
    output = Path(__file__).parents[1] / "travel_v16.json"
    output.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
