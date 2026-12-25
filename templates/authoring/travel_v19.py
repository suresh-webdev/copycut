"""V19 forest getaway with a 4:3 title, water activity and headlamp transition."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from same_clip import apply as apply_same_clip
from travel_v6 import title
from travel_v10 import ms, video

from copycut_schema import validate_project

END = 414
SHOTS = (
    (0, 10, "trees_from_road", "wide", "scenery", "dark", "opener"),
    (10, 38, "traveler_through_grass", "wide", "person", "warm", "people"),
    (38, 56, "passenger_interior_detail", "detail", "object", "cool", "detail"),
    (56, 68, "hands_on_wheel", "detail", "object", "warm", "action"),
    (68, 98, "canopy_title_background", "wide", "scenery", "cool", "establishing"),
    (98, 110, "pool_first_reveal", "medium", "person", "cool", "action"),
    (110, 130, "person_on_flotation_ring", "medium", "person", "bright", "action"),
    (130, 155, "swimmer_at_waterline", "medium", "person", "cool", "action"),
    (155, 181, "leaving_by_car", "wide", "vehicle", "muted", "transition"),
    (181, 208, "swimmer_from_poolside", "wide", "person", "saturated", "action"),
    (208, 241, "hilltop_portrait", "medium", "person", "muted", "people"),
    (241, 267, "walk_among_pines", "wide", "person", "warm", "establishing"),
    (267, 286, "offroad_headlights", "wide", "vehicle", "warm", "action"),
    (298, 328, "sun_through_leaves", "wide", "scenery", "dark", "detail"),
    (328, 353, "woodland_lodge", "wide", "scenery", "warm", "establishing"),
    (353, 362, "tall_pines_first_height", "wide", "scenery", "warm", "establishing"),
    (362, 370, "tall_pines_second_height", "wide", "scenery", "warm", "transition"),
    (370, 378, "tall_pines_third_height", "wide", "scenery", "warm", "transition"),
    (378, 383, "tall_pines_last_height", "wide", "scenery", "warm", "transition"),
    (383, END, "vehicle_heading_into_hills", "extreme_wide", "vehicle", "saturated", "closer"),
)


def keys(start: int, *values: tuple[int, float]) -> list[dict[str, Any]]:
    return [{"tMs": ms(frame) - ms(start), "v": value} for frame, value in values]


def light_trail() -> dict[str, Any]:
    start = 284
    angles = [math.radians(30 + i * 11) for i in range(13)]
    outer = [[0.5 + 0.47 * math.cos(a), 0.5 + 0.47 * math.sin(a)] for a in angles]
    inner = [[0.5 + 0.43 * math.cos(a), 0.5 + 0.43 * math.sin(a)] for a in reversed(angles)]
    return {
        "id": "headlamp_trail", "type": "shape", "startMs": ms(start), "endMs": ms(298),
        "zIndex": 8, "blend": "screen", "fill": {"kind": "solid", "color": "#FFDCB1"},
        "geometry": {"fit": "cover", "keyframes": [
            {"tMs": 0, "x": 0.30, "y": 0.31, "w": 0.39, "h": 0.52}
        ]},
        "clip": {"shape": "polygon", "points": outer + inner},
        "tracks": {
            "clipProgress": [{"tMs": 0, "v": 0.999}],
            "rotate": keys(start, (284, 8), (288, -44), (293, -153), (297, -235)),
            "scale": keys(start, (284, 0.25), (289, 0.85), (293, 0.85), (297, 0.22)),
            "opacity": keys(start, (284, 0.55), (288, 1), (295, 0.8), (298, 0.05)),
        },
    }  # fmt: skip


def template() -> dict[str, Any]:
    layers = []
    for start, end, name, size, subject, mood, role in SHOTS:
        layer = video(name, start, end, size, subject, mood, role)
        if name == "hilltop_portrait":
            layer["tracks"] = {"grayscale": [{"tMs": 0, "v": 1}]}
        if name == "offroad_headlights":
            layer["tracks"] = {
                "brightness": keys(start, (267, 1), (281, 1), (284, 0.4), (286, 0.05))
            }
        if name == "sun_through_leaves":
            layer["tracks"] = {
                "motionSmear": keys(start, (298, 118), (304, 0)),
                "smearAngle": [{"tMs": 0, "v": 22}],
                "brightness": keys(start, (298, 0.65), (301, 1.25), (305, 1)),
            }
        if name == "vehicle_heading_into_hills":
            layer["slot"]["signature"]["notes"] = (
                "A wide open view with the vehicle moving away into the landscape. "
                "The land stays prominent as the departure finishes the sequence."
            )
        layers.append(layer)
    # An extra-condensed face: the reference's ink is 2.70x as wide as tall (0.674 x 0.332 of the
    # frame); bundled League Gothic at 87.5% width is 2.91, Impact was 4.7 and spilled out.
    title_layer = title(
        "place", 77, 110, "VAGAMON", "#EB1306", 0.443, "League Gothic Semi Condensed", 400
    )
    # fitted on a render to the reference's ink box; 400 as the font has no bold (900 was faked,
    # heavier than the reference's strokes)
    title_layer["style"]["letterSpacing"] = -0.025
    title_layer["tracks"] = {"opacity": keys(77, (77, 0.3), (80, 1))}
    layers.extend(
        [
            title_layer,
            title("credit", 87, 110, "ft. JAWJOOOO", "#DBAA76", 0.052, "Arial", 600, y=0.713),
            light_trail(),
        ]
    )
    return {
        "schemaVersion": "1.1", "id": "travel_v19", "kind": "template",
        "meta": {"title": "Woodland getaway", "durationMs": ms(END), "fps": 30,
                 "width": 1440, "height": 1080, "styleFamily": "forest-headlight-montage"},
        "background": {"type": "solid", "color": "#000000"},
        "provenance": {"createdBy": "hand"},
        "assets": [], "layers": layers,
        "warnings": [
            {"code": "FONT_APPROXIMATED", "layerId": "place",
             "message": "The source title and embossed credit use editable font substitutes."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "headlamp_trail",
             "message": "An animated shape approximates the hand-drawn headlamp streak."},
        ],
        "music": {"assetId": None, "beatsMs": []},
    }  # fmt: skip


if __name__ == "__main__":
    doc = template()
    apply_same_clip(doc, "travel_v19")
    validate_project(doc)
    output = Path(__file__).parents[1] / "travel_v19.json"
    output.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
