"""V20 fast travel sequence timed against the 306-frame, 25 fps source."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from travel_v10 import video

from copycut_schema import validate_project

END = 306
SHOTS = (
    (0, "dawn_through_trees", "wide", "scenery", "warm", "opener"),
    (5, "blue_motion_blur", "wide", "scenery", "dark", "transition"),
    (10, "group_running_on_hill", "wide", "people", "warm", "action"),
    (16, "passing_branches", "wide", "scenery", "warm", "transition"),
    (25, "face_in_natural_light", "close", "person", "warm", "people"),
    (30, "traveler_between_towers", "wide", "person", "cool", "establishing"),
    (34, "traveler_above_town", "wide", "person", "warm", "people"),
    (40, "iris_macro", "extreme_close", "person", "dark", "detail"),
    (44, "fabric_against_sky", "medium", "person", "warm", "action"),
    (49, "red_fabric_and_birds", "wide", "person", "muted", "action"),
    (54, "walker_in_wildflowers", "wide", "person", "warm", "people"),
    (59, "field_from_ground", "wide", "people", "warm", "action"),
    (64, "hand_in_sunlight", "detail", "person", "warm", "detail"),
    (69, "silhouettes_on_beach", "wide", "people", "warm", "action"),
    (74, "photographer_at_landmark", "medium", "person", "muted", "people"),
    (79, "traveler_in_stone_passage", "medium", "person", "dark", "people"),
    (84, "eyes_behind_fabric", "close", "person", "warm", "detail"),
    (89, "figure_in_shoreline_sunset", "wide", "person", "warm", "establishing"),
    (94, "running_on_open_plain", "wide", "person", "warm", "action"),
    (99, "friends_by_car", "wide", "people", "bright", "action"),
    (104, "sun_above_treetops", "wide", "scenery", "warm", "detail"),
    (109, "blurred_tree_line", "wide", "scenery", "warm", "transition"),
    (114, "figure_under_falls", "wide", "person", "warm", "action"),
    (119, "raised_arms_on_route", "wide", "person", "cool", "action"),
    (124, "walking_toward_sunrise", "wide", "person", "warm", "establishing"),
    (129, "footsteps_in_the_surf", "detail", "person", "cool", "detail"),
    (134, "arm_from_car_window", "detail", "person", "dark", "detail"),
    (139, "night_car_portrait", "wide", "person", "dark", "people"),
    (144, "lights_in_motion", "wide", "scenery", "warm", "transition"),
    (149, "lit_tower", "wide", "scenery", "dark", "establishing"),
    (154, "ridge_above_bend", "extreme_wide", "scenery", "muted", "establishing"),
    (159, "travel_hat_at_sunset", "medium", "person", "warm", "people"),
    (164, "small_house_on_the_water", "extreme_wide", "scenery", "cool", "establishing"),
    (169, "traveler_beside_arches", "medium", "person", "muted", "people"),
    (174, "daylit_portrait", "close", "person", "warm", "people"),
    (179, "path_below_mountains", "wide", "person", "cool", "establishing"),
    (184, "running_toward_the_range", "wide", "person", "cool", "action"),
    (189, "hand_at_waterfall", "detail", "person", "cool", "detail"),
    (194, "running_through_rocks", "wide", "person", "warm", "action"),
    (199, "bundled_traveler", "medium", "person", "bright", "people"),
    (204, "red_rock_motion", "wide", "scenery", "warm", "transition"),
    (209, "pair_running_on_shore", "wide", "people", "warm", "action"),
    (214, "person_on_woodland_path", "wide", "person", "cool", "action"),
    (219, "piggyback_in_meadow", "wide", "people", "warm", "people"),
    (224, "waterfront_at_blue_hour", "wide", "person", "dark", "establishing"),
    (230, "town_below_snow", "wide", "scenery", "cool", "establishing"),
    (236, "traveler_on_old_street", "medium", "person", "warm", "people"),
    (241, "curtain_motion", "wide", "scenery", "warm", "transition"),
    (246, "hand_along_flowers", "detail", "person", "bright", "detail"),
    (251, "leaf_at_water", "detail", "object", "cool", "detail"),
    (256, "hiker_under_clouds", "wide", "person", "warm", "establishing"),
    (261, "traveler_in_forest_hamlet", "wide", "person", "warm", "people"),
    (266, "bridge_in_motion", "wide", "scenery", "cool", "transition"),
    (271, "road_at_last_light", "wide", "scenery", "dark", "transition"),
    (276, "pause_under_tree", "wide", "person", "warm", "people"),
    (281, "departure_with_luggage", "wide", "person", "warm", "action"),
    (286, "birds_over_shore", "wide", "animal", "bright", "detail"),
    (291, "approaching_car_at_dusk", "wide", "person", "cool", "transition"),
    (296, "arms_against_twilight", "wide", "person", "warm", "establishing"),
    (301, "final_look", "close", "person", "warm", "closer"),
)
# Smear angles use the image-space direction of the streak.
SMEAR = {
    "blue_motion_blur": (112, -58),
    "passing_branches": (98, 4),
    "photographer_at_landmark": (45, 10),
    "blurred_tree_line": (118, 0),
    "lights_in_motion": (105, 21),
    "red_rock_motion": (110, 3),
    "curtain_motion": (94, 88),
    "bridge_in_motion": (84, -24),
}


def template() -> dict[str, Any]:
    layers = []
    for (start, name, shot, subject, mood, role), end in zip(
        SHOTS, [row[0] for row in SHOTS[1:]] + [END], strict=True
    ):
        layer = video(name, start, end, shot, subject, mood, role)
        layer.update(startMs=start * 40, endMs=end * 40)
        layer["slot"]["signature"]["minContinuousMs"] = (end - start) * 40
        if name in SMEAR:
            amount, angle = SMEAR[name]
            layer["tracks"] = {
                "motionSmear": [{"tMs": 0, "v": amount}],
                "smearAngle": [{"tMs": 0, "v": angle}],
            }
        if name == "night_car_portrait":
            layer["tracks"] = {
                "brightness": [
                    {"tMs": 0, "v": 0.9},
                    {"tMs": 80, "v": 1.53},
                    {"tMs": 160, "v": 1},
                ]
            }
        layers.append(layer)
    return {
        "schemaVersion": "1.1", "id": "travel_v20", "kind": "template",
        "meta": {"title": "Journeys in quick cuts", "durationMs": END * 40, "fps": 25,
                 "width": 1440, "height": 1080, "styleFamily": "fast-travel-montage"},
        "background": {"type": "solid", "color": "#000000"},
        "provenance": {"createdBy": "hand"},
        "assets": [], "layers": layers,
        "warnings": [
            {"code": "UNSUPPORTED_EFFECT", "layerId": "blue_motion_blur",
             "message": "Directional smear recreates the sweep with approximate strength."},
        ],
        "music": {"assetId": None, "beatsMs": []},
    }  # fmt: skip


if __name__ == "__main__":
    doc = template()
    validate_project(doc)
    output = Path(__file__).parents[1] / "travel_v20.json"
    output.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
