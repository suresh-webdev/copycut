"""V7 measured subject leads, independent strips, diagonal mattes and flash accents."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from same_clip import apply as apply_same_clip
from subject_boxes import apply as apply_subject_boxes
from travel_v10 import ms, video

from copycut_schema import validate_project

Box = tuple[float, float, float, float]


def region(
    name: str,
    start: int,
    end: int,
    subject: str = "scenery",
    z: int = 0,
    box: Box = (0, 0, 1, 1),
    *,
    mood: str = "cool",
    role: str = "establishing",
) -> dict[str, Any]:
    scale = "medium" if subject in ("person", "people") else "wide"
    layer = video(name, start, end, scale, subject, mood, role, box)
    layer["zIndex"] = z
    return layer


def stripe(low: float, high: float, slant: float) -> dict[str, Any]:
    """Cut the frame polygon by the two parallel edges of one diagonal panel."""
    points = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]
    for edge, sign in ((low, 1), (high, -1)):
        out = []
        for a, b in zip(points, points[1:] + points[:1], strict=True):
            da, db = (sign * (x + y * slant - edge) for x, y in (a, b))
            if da >= 0:
                out.append(a)
            if (da < 0) != (db < 0):
                mix = da / (da - db)
                out.append(tuple(x + mix * (y - x) for x, y in zip(a, b, strict=True)))
        points = out
    return {
        "clip": {"shape": "polygon", "points": [list(p) for p in points]},
        "tracks": {"clipProgress": [{"tMs": 0, "v": 0.9999, "ease": "hold"}]},
    }


def flash(name: str, start: int, end: int, **extra: Any) -> dict[str, Any]:
    return {
        "id": name, "type": "shape", "startMs": ms(start), "endMs": ms(end), "zIndex": 12,
        "fill": {"kind": "gradient", "colors": ["#FFF3B4", "#E6FFF8", "#B4EFF4"], "angle": 36},
        **extra,
    }  # fmt: skip


def cutout(name: str, target: str, start: int, end: int, kind: str) -> dict[str, Any]:
    layer = region(name, start, end, "people" if kind == "people" else "person", 10)
    layer["cutout"] = {"subject": kind, "continues": target}
    duration = ms(end) - ms(start)
    layer["tracks"] = {
        "brightness": [{"tMs": 0, "v": 6, "ease": "hold"}, {"tMs": min(34, duration), "v": 1}],
    }
    return layer


def template() -> dict[str, Any]:
    layers = [
        region("sunrise_traveler", 0, 12, "person", mood="warm", role="opener"),
        region("pack_animals", 12, 19, "animal"),
        region("hikers_on_ridge", 19, 24, "people"),
        region("meadow", 24, 28, "animal"),
        region("snow_bridge", 28, 37, "person"),
        region("horseback", 37, 60, "people"),
        region("snow_portrait", 45, 60, "person", 3, (0.10, 0.15, 0.79, 0.70)),
        region("waterfall_traveler", 60, 95, "person"),
        region("sheep_row", 75, 100, "animal", 3, (0, 1 / 3, 1, 1 / 3)),
        region("snow_row", 82, 100, "scenery", 3, (0, 0, 1, 1 / 3)),
        region("river_row", 86, 100, "scenery", 3, (0, 2 / 3, 1, 1 / 3)),
        region("left_valley", 95, 124, "animal", 4, (0, 0, 0.5, 1)),
        region("right_lake", 103, 124, "scenery", 4, (0.5, 0, 0.5, 1)),
        region("inset_peak", 111, 124, "scenery", 5, (0.35, 0.06, 0.30, 0.88)),
        region("friends_on_rocks", 124, 139, "people"),
        cutout("pack_lead", "pack_animals", 10, 12, "foreground"),
        cutout("friends_lead", "friends_on_rocks", 118, 124, "people"),
    ]
    # One picture seen through four windows (its snow line runs on from strip to strip): each
    # window is the whole picture box masked to its strip, and all four show one clip
    # (same_clip.py), so the matcher gives them the same moment.
    for i, onset in enumerate((3, 5, 6, 8)):
        window = region(f"intro_window_{i}", onset, 12, "scenery", 6, (0.30, 0.08, 0.465, 0.82))
        strip = {"x": 0.30 + 0.12 * i, "y": 0.08, "w": 0.105, "h": 0.82}
        window["mask"] = {"keyframes": [{"tMs": 0, **strip}]}
        layers.append(window)
    for i, (light, start, low, high) in enumerate((
        (139, 143, 0.590, 0.885),
        (147, 151, 0.292, 0.590),
        (153, 157, 0.885, 1.185),
        (165, 168, -0.006, 0.292),
        (170, 173, 1.185, 1.500),
    )):  # fmt: skip
        layer = region(f"diagonal_{i + 1}", start, 185, "scenery", 4)
        panel_clip = stripe(low, high, 0.5)
        layer.update(panel_clip)
        layers.extend([layer, flash(f"diag_flash_{i + 1}", light, start, **panel_clip)])
    for i, (light, start) in enumerate(((179, 181), (175, 177), (184, 185))):
        box = (0, i / 3, 1, 1 / 3)
        geometry = {"keyframes": [{"tMs": 0, **dict(zip("xywh", box, strict=True))}]}
        layers.append(flash(f"return_flash_{i + 1}", light, start, geometry=geometry))
        layers.append(region(f"return_row_{i + 1}", start, 224, "scenery", 5, box))
    meadow = region("closing_meadow", 203, 256, "animal", 6, mood="bright", role="closer")
    meadow.update(stripe(-0.4, 1, -0.31))
    meadow["clip"].update(cx=0.5, cy=0.5)
    meadow["tracks"]["clipProgress"] = [
        {"tMs": ms(start) - ms(203), "v": value, "ease": "hold"}
        for start, value in ((203, 0.36), (208, 0.53), (212, 0.71), (218, 0.88), (224, 1))
    ]
    layers.extend(
        [
            flash("closing_flash", 202, 203, **stripe(0.34, 0.64, -0.31)),
            meadow,
            region(
                "closing_snow_inset", 236, 256, "person", 7, (0.10, 0.16, 0.78, 0.68), role="people"
            ),
        ]
    )
    return {
        "schemaVersion": "1.1", "id": "travel_v7", "kind": "template",
        "meta": {"title": "Mountain panels", "durationMs": ms(256), "fps": 30,
                 "width": 1920, "height": 1080, "styleFamily": "directional-collage"},
        "background": {"type": "solid", "color": "#000000"},
        "provenance": {"createdBy": "hand"},
        "assets": [], "layers": layers,
        "warnings": [
            {"code": "UNSUPPORTED_EFFECT", "layerId": "snow_portrait",
             "message": "The window and its timings are approximate across the fast inner slats."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "closing_meadow",
             "message": "The moving diagonal inserts at the end are approximate."},
        ],
        "music": {"assetId": None, "beatsMs": [], "sections": [
            {"name": "Ridge and river", "startMs": 0},
            {"name": "Diagonal valley views", "startMs": ms(139)},
            {"name": "Closing meadow", "startMs": ms(177)},
        ]},
    }  # fmt: skip


if __name__ == "__main__":
    doc = template()
    apply_subject_boxes(doc, "travel_v7")
    apply_same_clip(doc, "travel_v7")
    validate_project(doc)
    output = Path(__file__).parents[1] / "travel_v7.json"
    output.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
