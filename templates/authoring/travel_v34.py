"""V34 sideways route edit, measured black pauses and misty landscape ending."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from travel_v10 import ms, video

from copycut_schema import validate_project

SCENES = (
    (0, 31, "ride_opener", "medium", "person", "opener"),
    (53, 78, "country_road", "wide", "scenery", "transition"),
    (99, 123, "road_activity", "wide", "people", "action"),
    (145, 169, "motorcycle_hold", "medium", "vehicle", "detail"),
    (190, 210, "wooded_approach", "wide", "scenery", "transition"),
    (210, 233, "green_ridge", "wide", "scenery", "establishing"),
    (233, 256, "rain_valley", "wide", "scenery", "establishing"),
    (256, 278, "misty_lake", "wide", "scenery", "establishing"),
    (278, 300, "trail_walker", "wide", "person", "people"),
    (300, 323, "distant_waterfall", "wide", "scenery", "establishing"),
    (323, 344, "waterfall_close", "wide", "scenery", "closer"),
)


def template() -> dict[str, Any]:
    layers = []
    for start, end, name, shot, subject, role in SCENES:
        layer = video(name, start, end, shot, subject, "cool", role)
        layer["geometry"]["sourceTurn"] = 90
        layers.append(layer)
    layers[0]["tracks"] = {
        "opacity": [{"tMs": ms(f), "v": v} for f, v in ((0, 0), (6, 1), (28, 1), (31, 0))]
    }
    layers[-1]["tracks"] = {"opacity": [{"tMs": 0, "v": 1}, {"tMs": ms(344) - ms(323), "v": 0}]}
    return {
        "schemaVersion": "1.1", "id": "travel_v34", "kind": "template",
        "meta": {"title": "A route into the mist", "durationMs": ms(344), "fps": 30,
                 "width": 1080, "height": 1920, "styleFamily": "sideways-landscapes"},
        "background": {"type": "solid", "color": "#000000"},
        "provenance": {"createdBy": "hand"},
        "assets": [], "layers": layers, "warnings": [],
        "music": {"assetId": None, "beatsMs": []},
    }  # fmt: skip


if __name__ == "__main__":
    doc = template()
    validate_project(doc)
    output = Path(__file__).parents[1] / "travel_v34.json"
    output.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
