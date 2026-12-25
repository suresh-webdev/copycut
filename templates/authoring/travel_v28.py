"""Hand-measured V28 inset sequence, macro detail and footage-filled title."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from travel_v10 import video

from copycut_schema import validate_project

FPS = 24
INSET = (0.0, 398 / 1280, 1.0, (882 - 398) / 1280)
MONTAGE = (66, 68, 70, 72, 74, 76, 78, 80, 82, 84, 86, 88)


def ms(frame: int) -> int:
    return (frame * 1000 + FPS // 2) // FPS


def inset(
    name: str, start: int, end: int, scale: str, subject: str, mood: str, role: str
) -> dict[str, Any]:
    layer = video(name, start, end, scale, subject, mood, role, INSET)
    layer.update(startMs=ms(start), endMs=ms(end))
    layer["slot"]["signature"]["minContinuousMs"] = ms(end) - ms(start)
    return layer


def template() -> dict[str, Any]:
    layers = [
        inset(name, start, end, "wide", "scenery", mood, role)
        for name, start, end, mood, role in (
            ("first_square", 0, 13, "cool", "opener"),
            ("building_corner", 13, 27, "cool", "establishing"),
            ("station", 27, 40, "neutral", "establishing"),
            ("towers", 40, 53, "cool", "establishing"),
            ("night_landmark", 53, 66, "warm", "establishing"),
        )
    ]
    for i, start in enumerate(MONTAGE):
        end = MONTAGE[i + 1] if i + 1 < len(MONTAGE) else 91
        layer = inset(f"rush_{i + 1}", start, end, "wide", "scenery", "dark", "transition")
        layer["tracks"] = {
            "scale": [{"tMs": 0, "v": 1.18}],
            "radialSmear": [{"tMs": 0, "v": 0.85}, {"tMs": ms(end) - ms(start), "v": 0.40}],
        }
        layers.append(layer)
    eye = inset("eye", 91, 184, "extreme_close", "person", "warm", "detail")
    eye["slot"]["signature"]["requiredDetails"] = ["eye", "eyes"]
    eye["slot"]["signature"]["notes"] = (
        "A centered macro view of an eye opening, holding, then closing on the next cut."
    )
    layers.extend([eye, inset("skyline", 184, 299, "wide", "scenery", "warm", "closer")])
    fill = inset("title_fill", 184, 299, "wide", "scenery", "cool", "detail")
    fill.update(zIndex=7, matte={"layerId": "title"})
    fill["tracks"] = {"opacity": [{"tMs": 0, "v": 0.95}]}
    layers.extend([fill, {
        "id": "title", "type": "text", "startMs": ms(184), "endMs": ms(299), "zIndex": 6,
        "text": "THIS IS LONDON", "editable": True, "position": {"x": 0.498, "y": 0.4885},
        # Fitted to the reference: at the old size the words were wider than the frame.
        "style": {"sizeRel": 0.0507, "weight": 900, "fontFamily": "Avenir Next",
                  "letterSpacing": -0.004,
                  "color": "#FFFFFF", "align": "center"},
    }, {
        "id": "subtitle", "type": "text", "startMs": ms(184), "endMs": ms(299), "zIndex": 8,
        "text": "Through My Lens", "editable": True, "position": {"x": 0.5025, "y": 0.5315},
        "style": {"sizeRel": 0.0286, "weight": 400, "fontFamily": "Marker Felt", "italic": True,
                  "color": "#264086", "align": "center"},
    }])  # fmt: skip
    return {
        "schemaVersion": "1.1", "id": "travel_v28", "kind": "template",
        "meta": {"title": "Through my lens", "durationMs": ms(299), "fps": FPS,
                 "width": 1080, "height": 1920, "styleFamily": "inset-montage"},
        "background": {"type": "solid", "color": "#000000"},
        "provenance": {"createdBy": "hand"},
        "assets": [], "layers": layers,
        "warnings": [
            {"code": "UNSUPPORTED_EFFECT", "layerId": "rush_1",
             "message": "The radial streaks use measured cuts and approximate strengths."},
            {"code": "FONT_APPROXIMATED", "layerId": "subtitle",
             "message": "The handwritten subtitle typeface is approximate."},
        ],
        "music": {"assetId": None, "beatsMs": []},
    }  # fmt: skip


if __name__ == "__main__":
    doc = template()
    validate_project(doc)
    output = Path(__file__).parents[1] / "travel_v28.json"
    output.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
