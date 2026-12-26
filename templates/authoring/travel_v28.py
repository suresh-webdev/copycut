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
# Clips shown inside the iris, a new one every five frames (the change inside the iris per
# frame), each stronger than the last (by eye), until the eye closes.
IRIS = (0.3778, 0.4367, 0.2389, 0.1344)  # a 172 px square round the iris, reference pixels
IRIS_CLIPS = ((127, 0.25), (132, 0.3), (137, 0.35), (142, 0.45), (147, 0.55), (152, 0.7),
              (157, 0.8), (162, 0.8), (167, 0.85), (172, 0.9), (177, 0.9))  # fmt: skip
# Captions under the eye: hard cuts on 118, 153 and off on 183.
# The closing shot, its title and subtitle enter large and out of focus and settle in three
# frames: size from the title's width on each frame against its settled width, blur by eye.
ENTRY = ((184, 1.25, 3), (185, 1.15, 3), (186, 1.07, 2.5), (187, 1, 0))
CAPTIONS = ((118, 153, "EVERY FILMMAKER SEES"), (153, 183, "THE WORLD DIFFERENTLY."))


def ms(frame: int) -> int:
    return (frame * 1000 + FPS // 2) // FPS


def inset(
    name: str, start: int, end: int, scale: str, subject: str, mood: str, role: str
) -> dict[str, Any]:
    layer = video(name, start, end, scale, subject, mood, role, INSET)
    layer.update(startMs=ms(start), endMs=ms(end))
    layer["slot"]["signature"]["minContinuousMs"] = ms(end) - ms(start)
    return layer


def entering(start: int = 184) -> dict[str, Any]:
    """Tracks of a layer that enters with the closing shot, about the middle of the frame."""
    tracks: dict[str, Any] = {
        key: [{"tMs": ms(f) - ms(start), "v": row[i], "ease": "hold"} for f, *row in ENTRY]
        for i, key in enumerate(("scale", "blur"))
    }
    return tracks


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
    layers.append(eye)
    for i, (start, opacity) in enumerate(IRIS_CLIPS):
        clip = video(f"iris_{i + 1}", start, start + 5, "wide", "scenery", "cool", "detail", IRIS)
        clip.update(startMs=ms(start), endMs=ms(start + 5), zIndex=2, clip={"shape": "ellipse"})
        clip["slot"]["signature"]["minContinuousMs"] = ms(start + 5) - ms(start)
        clip["tracks"] = {
            "clipProgress": [{"tMs": 0, "v": 0.7071, "ease": "hold"}],  # the circle in the square
            "opacity": [{"tMs": 0, "v": opacity, "ease": "hold"}],
        }
        layers.append(clip)
    for i, (start, end, words) in enumerate(CAPTIONS):
        layers.append({
            "id": f"caption_{i + 1}", "type": "text", "startMs": ms(start), "endMs": ms(end),
            "zIndex": 5, "text": words, "editable": True, "position": {"x": 0.498, "y": 0.6652},
            "style": {"sizeRel": 0.0206, "weight": 700, "fontFamily": "Avenir Next",
                      "letterSpacing": -0.07, "color": "#F4CE3C", "align": "center"},
        })  # fmt: skip
    skyline = inset("skyline", 184, 299, "wide", "scenery", "warm", "closer")
    skyline["tracks"] = entering()
    layers.append(skyline)
    # A text that is a matte cannot carry tracks, so the footage-filled title starts settled
    # (187) and a flat blue copy of it stands in while it is large and out of focus.
    fill = inset("title_fill", 187, 299, "wide", "scenery", "cool", "detail")
    fill.update(zIndex=7, matte={"layerId": "title"})
    fill["tracks"] = {"opacity": [{"tMs": 0, "v": 0.95}]}
    lettering = {
        "text": "THIS IS LONDON", "editable": True, "position": {"x": 0.498, "y": 0.4885},
        # Fitted to the reference: at the old size the words were wider than the frame.
        "style": {"sizeRel": 0.0507, "weight": 900, "fontFamily": "Avenir Next",
                  "letterSpacing": -0.004,
                  "color": "#FFFFFF", "align": "center"},
    }  # fmt: skip
    middle = {"anchorX": [{"tMs": 0, "v": 0.5}], "anchorY": [{"tMs": 0, "v": 0.5}]}
    layers.extend([fill, {
        "id": "title", "type": "text", "startMs": ms(187), "endMs": ms(299), "zIndex": 6,
        **lettering,
    }, {
        "id": "title_entry", "type": "text", "startMs": ms(184), "endMs": ms(187), "zIndex": 6,
        **lettering, "style": {**lettering["style"], "color": "#6F8FC8"},
        "tracks": {**entering(), **middle},
    }, {
        "id": "subtitle", "type": "text", "startMs": ms(184), "endMs": ms(299), "zIndex": 8,
        "text": "Through My Lens", "editable": True, "position": {"x": 0.5025, "y": 0.5315},
        "style": {"sizeRel": 0.0286, "weight": 400, "fontFamily": "Marker Felt", "italic": True,
                  "color": "#264086", "align": "center"},
        "tracks": {**entering(), **middle},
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
            {"code": "UNSUPPORTED_EFFECT", "layerId": "iris_1",
             "message": "The iris clips have a hard round edge and do not follow the eye's "
                        "slow push-in; the reference feathers them into the iris."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "caption_1",
             "message": "The faint streaks of light beside the captions are not drawn."},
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
