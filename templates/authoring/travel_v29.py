"""V29 measured type build, travel montage and coast bookend at 30 fps."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from same_clip import apply as apply_same_clip
from travel_v10 import ms, video

from copycut_schema import validate_project

SHOTS = (
    (74, "hillside", "wide", "scenery", "opener"),
    (78, "local_activity", "medium", "people", "people"),
    (84, "palm_valley", "wide", "scenery", "establishing"),
    (88, "bird_detail", "detail", "animal", "detail"),
    (94, "valley_path", "wide", "scenery", "establishing"),
    (113, "palm_route", "wide", "scenery", "establishing"),
    (123, "street_arrival", "wide", "vehicle", "transition"),
    (132, "mountain_town", "wide", "scenery", "establishing"),
    (137, "hillside_return", "wide", "scenery", "establishing"),
    (153, "street_detail", "medium", "animal", "detail"),
    (157, "town_facade", "wide", "scenery", "establishing"),
    (163, "town_overview", "wide", "scenery", "establishing"),
    (168, "town_overhead", "wide", "scenery", "establishing"),
    (173, "boardwalk", "wide", "scenery", "transition"),
    (182, "birds_on_water", "wide", "animal", "action"),
    (192, "coastal_hills", "wide", "scenery", "establishing"),
    (202, "coastal_shelter", "wide", "person", "people"),
    (211, "coast_reveal", "wide", "scenery", "establishing"),
    (216, "coast_ending", "wide", "scenery", "closer"),
)


def template() -> dict[str, Any]:
    starts = [row[0] for row in SHOTS] + [229]
    layers = [
        video(name, start, min(end, 103) if start == 94 else end, scale, subject, "muted", role)
        for (start, name, scale, subject, role), end in zip(SHOTS, starts[1:], strict=True)
    ]
    layers += [
        video("bird_strip", 103, 113, "detail", "animal", "warm", "detail", (0, 0, 1, 1 / 3)),
        video(
            "road_strip", 103, 113, "wide", "vehicle", "cool", "transition", (0, 1 / 3, 1, 2 / 3)
        ),
    ]
    for start, name, words, x, y, size, color, font in (
        (4, "intro_article", "a", 0.445, 0.442, 0.039, "#FAFAF7", "Arial"),
        (21, "intro_glimpse", "glimpse", 0.48, 0.478, 0.066, "#FAFAF7", "Arial"),
        (40, "intro_of", "of", 0.445, 0.514, 0.055, "#FAFAF7", "Arial"),
        (61, "destination", "Colombia", 0.50, 0.548, 0.08, "#86A762", "Georgia"),
    ):
        layers.append({
            "id": name, "type": "text", "startMs": ms(start), "endMs": ms(74),
            "zIndex": 5, "text": words, "editable": True,
            "position": {"x": x, "y": y},
            "style": {"fontFamily": font, "sizeRel": size,
                      "weight": 400 if name == "destination" else 800,
                      "color": color, "align": "center"},
        })  # fmt: skip
    return {
        "schemaVersion": "1.1", "id": "travel_v29", "kind": "template",
        "meta": {"title": "A glimpse of a place", "durationMs": ms(229), "fps": 30,
                 "width": 1080, "height": 1920, "styleFamily": "title-place-montage"},
        "background": {"type": "solid", "color": "#000000"},
        "provenance": {"createdBy": "hand"},
        "assets": [], "layers": layers,
        "warnings": [{"code": "FONT_APPROXIMATED", "layerId": "destination",
                      "message": "The green destination word uses an approximate typeface."}],
        "music": {"assetId": None, "beatsMs": []},
    }  # fmt: skip


if __name__ == "__main__":
    doc = template()
    apply_same_clip(doc, "travel_v29")
    validate_project(doc)
    output = Path(__file__).parents[1] / "travel_v29.json"
    output.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
