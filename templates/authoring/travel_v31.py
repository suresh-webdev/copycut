"""V31 phone-camera montage with a timed caption, soft shot overlaps and storm beat."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from same_clip import apply as apply_same_clip
from travel_v6 import title
from travel_v10 import ms, video

from copycut_schema import validate_project

END = 426
SHOTS = (
    (0, 7, "waterfall_hand_opening", "detail", "scenery", "warm", "opener"),
    (7, 14, "window_road_detail", "medium", "vehicle", "muted", "transition"),
    (14, 20, "circle_above", "detail", "object", "neutral", "detail"),
    (20, 29, "rotating_warm_interior", "medium", "scenery", "warm", "transition"),
    (29, 34, "graphic_canopy", "detail", "object", "cool", "detail"),
    (34, 40, "sun_on_moss", "detail", "scenery", "warm", "detail"),
    (40, 44, "figure_on_forest_floor", "wide", "person", "dark", "people"),
    (44, 51, "traveler_at_golden_lookout", "wide", "person", "warm", "establishing"),
    (51, 56, "portrait_by_waterfall", "close", "person", "warm", "people"),
    (56, 74, "birds_over_coast_at_dusk", "wide", "animal", "warm", "establishing"),
    (73, 124, "turn_at_the_shore", "medium", "person", "muted", "people"),
    (122, 126, "photographer_pointing", "medium", "person", "muted", "people"),
    (126, 129, "waterline_footstep", "detail", "person", "neutral", "detail"),
    (129, 132, "bird_in_open_cloud", "wide", "animal", "muted", "transition"),
    (132, 134, "foam_and_sand", "detail", "scenery", "bright", "detail"),
    (134, 163, "leading_the_camera_along_shore", "medium", "person", "neutral", "action"),
    (161, 190, "cloud_on_forest_slope", "wide", "scenery", "muted", "establishing"),
    (188, 215, "dawn_photographer", "wide", "person", "warm", "people"),
    (215, 242, "footfalls_at_the_break", "detail", "person", "neutral", "detail"),
    (242, 261, "storm_and_lightning", "wide", "scenery", "dark", "transition"),
    (261, 290, "traveler_facing_peaks", "medium", "person", "muted", "establishing"),
    (290, 319, "reaching_in_woods", "medium", "person", "saturated", "people"),
    (319, 349, "portrait_from_side", "close", "person", "warm", "people"),
    (347, 376, "looking_towards_waterfall", "medium", "person", "muted", "establishing"),
    (375, 409, "watching_the_sea_closer", "medium", "person", "cool", "closer"),
)
OVERLAPS = {
    "turn_at_the_shore": 2,
    "photographer_pointing": 2,
    "cloud_on_forest_slope": 2,
    "dawn_photographer": 2,
    "looking_towards_waterfall": 2,
    "watching_the_sea_closer": 1,
}


def track(start: int, *points: tuple[int, float]) -> list[dict[str, Any]]:
    return [{"tMs": ms(frame) - ms(start), "v": value} for frame, value in points]


def template() -> dict[str, Any]:
    layers = []
    for depth, (start, end, name, shot, subject, mood, role) in enumerate(SHOTS):
        layer = video(name, start, end, shot, subject, mood, role)
        layer["zIndex"] = depth
        if name in OVERLAPS:
            frames = OVERLAPS[name]
            layer["tracks"] = {
                "opacity": track(start, (start, 0.22), (start + frames, 1)),
                "radialSmear": track(start, (start, 0.45), (start + frames, 0)),
            }
        if name == "footfalls_at_the_break":
            layer["tracks"] = {"brightness": track(start, (215, 1), (239, 1), (242, 0.4))}
        if name == "storm_and_lightning":
            layer["tracks"] = {
                "brightness": track(
                    242,
                    (242, 0.57),
                    (246, 1.14),
                    (247, 0.84),
                    (250, 1.72),
                    (253, 0.82),
                    (254, 1.18),
                    (257, 0.92),
                    (261, 0.86),
                ),
            }
        layers.append(layer)
    layers[10]["slot"]["signature"]["notes"] = (
        "A medium, readable figure turns at the waterline with waves visible behind the face."
    )
    layers[-1]["slot"]["signature"]["notes"] = (
        "A steady closing portrait of someone looking out into a wide shore."
    )
    caption = title(
        "opener_caption",
        0,
        74,
        "Pov: You bring your iPhone everywhere",
        "#F1F0E9",
        0.037,
        "Arial",
        700,
        x=0.4995,
        y=0.4995,
    )
    # Bold italic in the reference; fitted to its lettering (the upright face was 12% wide).
    caption["style"].update(italic=True, letterSpacing=-0.03)
    caption["zIndex"] = 30
    layers.append(caption)
    for start, end, words, font in (
        (122, 126, "Go.", "Arial Narrow"),
        (126, 129, "Go", "Courier New"),
        (129, 132, "GO.", "Impact"),
        (132, 134, "Go.", "Georgia"),
    ):
        go = title(f"go_{start}", start, end, words, "#FAF8EE", 0.052, font, 400)
        go["zIndex"] = 30
        layers.append(go)
    return {
        "schemaVersion": "1.1", "id": "travel_v31", "kind": "template",
        "meta": {"title": "A camera everywhere", "durationMs": ms(END), "fps": 30,
                 "width": 1918, "height": 1080, "styleFamily": "coast-with-lookout-montage"},
        "background": {"type": "solid", "color": "#000000"},
        "provenance": {"createdBy": "hand"},
        "assets": [], "layers": layers,
        "warnings": [
            {"code": "FONT_APPROXIMATED", "layerId": "go_122",
             "message": "Editable fonts approximate the condensed and geometric title treatments."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "cloud_on_forest_slope",
             "message": "The double-exposure overlaps use timed opacity and approximate smear."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "storm_and_lightning",
             "message": "Keyed flashes approximate lightning illumination through the clouds."},
        ],
        "music": {"assetId": None, "beatsMs": []},
    }  # fmt: skip


if __name__ == "__main__":
    doc = template()
    apply_same_clip(doc, "travel_v31")
    validate_project(doc)
    output = Path(__file__).parents[1] / "travel_v31.json"
    output.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
