"""V22 shot boundaries and title occlusion, measured on the 30 fps reference."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from subject_boxes import apply as apply_subject_boxes
from travel_v10 import ms, video

from copycut_schema import validate_project

# The visual sequence advances from street scale to vehicles, then human-scale details.
# Repeated vehicles are different actions or views, while the night entrance is reprised at the end.
SHOTS = (
    (0, "night_establishing", "wide", "scenery", "dark", "opener"),
    (29, "crossing_walk", "medium", "person", "cool", "action"),
    (47, "title_entrance", "medium", "person", "neutral", "people"),
    (114, "city_push", "wide", "scenery", "cool", "transition"),
    (132, "car_neon", "medium", "vehicle", "dark", "action"),
    (146, "passenger_view", "medium", "person", "dark", "people"),
    (168, "road_motion", "wide", "vehicle", "muted", "action"),
    (186, "car_side_profile", "wide", "vehicle", "bright", "action"),
    (202, "shopfront", "wide", "scenery", "neutral", "establishing"),
    (221, "transit_detail", "detail", "object", "dark", "detail"),
    (239, "platform_traveler", "medium", "person", "cool", "people"),
    (255, "night_crossing", "wide", "people", "dark", "action"),
    (272, "rail_overpass", "wide", "vehicle", "cool", "action"),
    (290, "bus_crossing", "wide", "vehicle", "dark", "action"),
    (309, "store_entrance", "medium", "person", "warm", "people"),
    (326, "temple_facade", "wide", "scenery", "cool", "establishing"),
    (343, "highway_exit", "wide", "vehicle", "bright", "transition"),
    (361, "street_vending", "medium", "person", "neutral", "people"),
    (373, "ticket_detail", "detail", "object", "cool", "detail"),
    (384, "selection_detail", "detail", "object", "warm", "detail"),
    (394, "passenger_close", "close", "person", "dark", "people"),
    (413, "daytime_departure", "wide", "vehicle", "warm", "action"),
    (431, "night_return", "wide", "scenery", "dark", "closer"),
)

# Light leaks straddle the actual cut. Warm full-screen gradients approximate the elements
# whose original source and blend mode cannot be recovered from the flattened reference.
LEAKS = (
    (27, 28, 31),
    (111, 113, 116),
    (144, 145, 148),
    (165, 167, 170),
    (219, 220, 222),
    (251, 253, 256),
    (307, 308, 311),
    (392, 393, 395),
)


def template() -> dict[str, Any]:
    layers = [
        video(name, f, end, shot, subject, mood, role)
        for (f, name, shot, subject, mood, role), end in zip(
            SHOTS, [row[0] for row in SHOTS[1:]] + [450], strict=True
        )
    ]
    for layer in layers:
        layer["effects"] = [
            {"type": "color_grade", "params": {"look": "cinematic", "strength": 0.7}}
        ]
    # The push is five held stills of one clip, not a smooth zoom (frames inside a step are
    # identical): each step's size from a billboard's width against the last still's, its
    # smear by eye.
    steps = ((114, 0, 1.96, 0.25), (118, 0.25, 2.3, 0.7), (122, 0.5, 1.14, 0.35),
             (126, 0.75, 1.1, 0), (129, 1, 1, 0))  # fmt: skip
    for track, column in (("timeMap", 1), ("scale", 2), ("radialSmear", 3)):
        keys = [{"tMs": ms(row[0]) - ms(114), "v": row[column], "ease": "hold"} for row in steps]
        if track == "timeMap":
            layers[3][track] = keys
        else:
            layers[3].setdefault("tracks", {})[track] = keys
    # Lettering fitted to the reference's red ink (within 0.5% of the frame) with the bundled
    # heavy face drawn 80% as wide; the small words sit under the title's two ends.
    red = {"fontFamily": "Arial Black", "weight": 900, "color": "#B70000", "align": "center"}
    title = {
        "id": "title", "type": "text", "startMs": ms(47), "endMs": ms(111), "zIndex": 5,
        "text": "JAPAN", "editable": True, "position": {"x": 0.5, "y": 0.252},
        "style": {**red, "sizeRel": 0.443, "scaleY": 1.25, "letterSpacing": -0.043},
    }  # fmt: skip
    words = [
        {"id": f"title_{text.lower()}", "type": "text", "startMs": ms(start), "endMs": ms(end),
         "zIndex": 5, "text": text, "editable": True, "position": {"x": x, "y": 0.5208},
         "style": {**red, "sizeRel": size, "scaleY": scale_y, "letterSpacing": -0.02}}
        for text, start, end, x, size, scale_y in (
            ("ONE", 62, 80, 0.1335, 0.121, 1.085), ("WEEK", 62, 80, 0.83, 0.121, 1.085),
            ("WITH", 80, 111, 0.135, 0.105, 1.25), ("HER", 80, 111, 0.881, 0.105, 1.25),
        )
    ]  # fmt: skip
    foreground = video("title_foreground", 47, 111, "medium", "person", "neutral", "people")
    foreground.update(zIndex=6, cutout={"subject": "person", "continues": "title_entrance"})
    # Over the people in front of it the title still reads: its letters' outline, 2 px of the
    # reference's 718 (most red runs across its lines on frame 70), is drawn on top of them.
    outline = {**title, "id": "title_outline", "zIndex": 7,
               "style": {**title["style"], "outlineRel": 0.0028}}  # fmt: skip
    layers.extend([title, *words, foreground, outline])
    for start, peak, end in LEAKS:
        layers.append({
            "id": f"leak_{start}", "type": "shape", "zIndex": 8, "blend": "screen",
            "startMs": ms(start), "endMs": ms(end),
            "fill": {"kind": "gradient", "colors": ["#A32C24", "#F46A39", "#FFF4BA"],
                     "angle": 30},
            "tracks": {"opacity": [
                {"tMs": 0, "v": 0.3, "ease": "linear"},
                {"tMs": ms(peak) - ms(start), "v": 0.96, "ease": "linear"},
                {"tMs": ms(end) - ms(start), "v": 0, "ease": "linear"},
            ]},
        })  # fmt: skip
    return {
        "schemaVersion": "1.1", "id": "travel_v22", "kind": "template",
        "meta": {"title": "Japan after dark", "durationMs": 15000, "fps": 30,
                 "width": 1920, "height": 1080, "styleFamily": "city-film-burn"},
        "background": {"type": "solid", "color": "#000000"},
        "provenance": {"createdBy": "hand"},
        "assets": [], "layers": layers,
        "warnings": [
            {"code": "UNSUPPORTED_EFFECT", "layerId": "city_push",
             "message": "The smear of each held still is set by eye."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "leak_27",
             "message": "Film burn timing is measured. Light textures are approximate."},
            {"code": "FONT_APPROXIMATED", "layerId": "title",
             "message": "Title face is a bundled stand-in fitted to the reference's size."},
        ],
        "music": {"assetId": None, "beatsMs": []},
    }  # fmt: skip


if __name__ == "__main__":
    doc = template()
    apply_subject_boxes(doc, "travel_v22")
    validate_project(doc)
    output = Path(__file__).parents[1] / "travel_v22.json"
    output.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
