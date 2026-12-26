"""V7: strip windows, rows, halves and diagonal panels that each enter over-exposed.

Read frame by frame (2026-12-26). A panel's first two to four frames are its own picture
over-exposed (dark hair stays dark, grass turns yellow, a lake cyan: a plain gain, about 8,
with the whites a little under full), then it settles. A strip of a window pops in as a
pale shape a little larger than the strip, one or two frames before the strip. A subject
that arrives ahead of its shot is a plain white shape first, then itself."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from same_clip import apply as apply_same_clip
from subject_boxes import apply as apply_subject_boxes
from travel_v10 import ms, video

from copycut_schema import validate_project

Box = tuple[float, float, float, float]


def steps(start: int, *keys: tuple[int, float]) -> list[dict[str, Any]]:
    return [{"tMs": ms(frame) - ms(start), "v": value, "ease": "hold"} for frame, value in keys]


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
    washed: int = 0,
) -> dict[str, Any]:
    """A shot settled from `start`; it shows `washed` frames earlier, over-exposed."""
    scale = "medium" if subject in ("person", "people") else "wide"
    first = start - washed
    layer = video(name, first, end, scale, subject, mood, role, box)
    layer["zIndex"] = z
    if washed:
        layer["tracks"] = {
            "brightness": steps(first, (first, 8), (start, 1)),
            "contrast": steps(first, (first, 0.88), (start, 1)),
        }
    return layer


def windows(
    name: str, box: Box, strips: list[tuple[float, float, int, int]], end: int, z: int,
    subject: str, grow: float, **labels: str,
) -> list[dict[str, Any]]:  # fmt: skip
    """One picture seen through strips: each strip (x, width, first frame, frames its pale
    shape shows before it) is the whole picture box masked to the strip, and all show one
    clip at one moment (same_clip.py). The pale shape is the strip grown about the picture's
    centre, under the strips already there."""
    x0, y0, w0, h0 = box
    cx, cy = x0 + w0 / 2, y0 + h0 / 2
    layers = []
    for i, (x, w, onset, lit) in enumerate(strips):
        window = region(f"{name}_{i}", onset, end, subject, z, box, **labels)
        window["mask"] = {"keyframes": [{"tMs": 0, "x": x, "y": y0, "w": w, "h": h0}]}
        layers.append(window)
        if lit:
            left, top = cx + (x - cx) * grow, max(0.0, cy + (y0 - cy) * grow)
            pale = {"x": left, "y": top, "w": w * grow, "h": min(1.0, h0 * grow)}
            pale = {key: round(value, 4) for key, value in pale.items()}
            layers.append(flash(f"{name}_{i}_flash", onset - lit, onset, z=z - 1,
                                geometry={"keyframes": [{"tMs": 0, **pale}]}))  # fmt: skip
    return layers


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
        "id": name, "type": "shape", "startMs": ms(start), "endMs": ms(end),
        "zIndex": extra.pop("z", 12),
        "fill": {"kind": "gradient", "colors": ["#FFF3B4", "#E6FFF8", "#B4EFF4"], "angle": 36},
        **extra,
    }  # fmt: skip


def cutout(name: str, target: str, start: int, end: int, kind: str, white: int) -> dict[str, Any]:
    """The next shot's subject, ahead of its cut: a white shape for `white` frames, then itself."""
    layer = region(name, start, end, "people" if kind == "people" else "person", 10)
    layer["cutout"] = {"subject": kind, "continues": target}
    layer["tracks"] = {
        "brightness": steps(start, (start, 0), (start + white, 1)),
        "invert": steps(start, (start, 1), (start + white, 0)),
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
        region("waterfall_traveler", 60, 95, "person"),
        region("sheep_row", 75, 100, "animal", 3, (0, 1 / 3, 1, 1 / 3), washed=2),
        region("snow_row", 82, 100, "scenery", 3, (0, 0, 1, 1 / 3), washed=3),
        region("river_row", 86, 100, "scenery", 3, (0, 2 / 3, 1, 1 / 3), washed=2),
        region("left_valley", 95, 124, "animal", 4, (0, 0, 0.5, 1), washed=3),
        region("right_lake", 103, 124, "scenery", 4, (0.5, 0, 0.5, 1), washed=3),
        region("friends_on_rocks", 124, 139, "people"),
        cutout("pack_lead", "pack_animals", 10, 12, "foreground", 1),
        cutout("waterfall_lead", "waterfall_traveler", 54, 60, "person", 3),
        cutout("friends_lead", "friends_on_rocks", 118, 124, "people", 3),
        # Strip edges, first frames and pale frames measured on the reference's pixels.
        *windows(
            "intro_window",
            (0.249, 0.154, 0.476, 0.692),
            [
                (0.249, 0.101, 4, 1),
                (0.374, 0.101, 6, 1),
                (0.499, 0.102, 8, 1),
                (0.625, 0.1, 9, 1),
            ],
            12,
            6,
            "scenery",
            1.18,
        ),
        # Seven strips, in from the second and sixth towards the middle and the ends.
        *windows(
            "snow_window",
            (0.081, 0.083, 0.834, 0.834),
            [
                (0.081 + 0.1197 * i, 0.1157, onset, 1)
                for i, onset in enumerate((52, 45, 49, 52, 49, 45, 52))
            ],
            60,
            3,
            "person",
            1.2,
        ),
        *windows(
            "inset_window",
            (0.307, 0.157, 0.386, 0.687),
            [
                (0.307, 0.125, 109, 0),
                (0.438, 0.124, 113, 2),
                (0.568, 0.125, 117, 2),
            ],
            124,
            6,
            "scenery",
            1.144,
        ),
    ]
    for i, (light, start, low, high) in enumerate((
        (139, 143, 0.590, 0.885),
        (147, 151, 0.292, 0.590),
        (153, 157, 0.885, 1.185),
        (165, 168, -0.006, 0.292),
        (170, 173, 1.185, 1.500),
    )):  # fmt: skip
        layer = region(f"diagonal_{i + 1}", start, 185, "scenery", 4, washed=start - light)
        panel_clip = stripe(low, high, 0.5)
        layer["clip"] = panel_clip["clip"]
        layer["tracks"].update(panel_clip["tracks"])
        layers.append(layer)
    for i, (light, start) in enumerate(((179, 181), (175, 177), (184, 185))):
        box = (0, i / 3, 1, 1 / 3)
        row = region(f"return_row_{i + 1}", start, 224, "scenery", 5, box, washed=start - light)
        layers.append(row)
    # The meadow opens as a leaning band that widens to the right, the left, the right and
    # the left again (edges measured as x - 0.325 y): five bands onto one picture, linked in
    # same_clip.py, each over-exposed for its first frame.
    bands = ((203, 0.2035, 0.4595), (208, 0.4595, 0.7095), (212, -0.0525, 0.2035),
             (218, 0.7095, 2), (224, -2, -0.0525))  # fmt: skip
    for i, (start, low, high) in enumerate(bands):
        name = "closing_meadow" if i == 0 else f"closing_meadow_{i + 1}"
        band = region(name, start, 256, "animal", 7, mood="bright", role="closer", washed=1)
        panel_clip = stripe(low, high, -0.325)
        band["clip"] = panel_clip["clip"]
        band["tracks"].update(panel_clip["tracks"])
        layers.append(band)
    layers.extend(windows("closing_window", (0, 0.159, 1, 0.68), [
        (0, 0.113, 236, 1), (0.127, 0.117, 238, 1), (0.254, 0.119, 241, 2), (0.383, 0.117, 242, 1),
        (0.508, 0.117, 244, 1), (0.633, 0.119, 246, 1), (0.76, 0.117, 249, 1), (0.89, 0.11, 252, 1),
    ], 256, 9, "person", 1, role="people"))  # fmt: skip
    return {
        "schemaVersion": "1.1", "id": "travel_v7", "kind": "template",
        "meta": {"title": "Mountain panels", "durationMs": ms(256), "fps": 30,
                 "width": 1920, "height": 1080, "styleFamily": "directional-collage"},
        "background": {"type": "solid", "color": "#000000"},
        "provenance": {"createdBy": "hand"},
        "assets": [], "layers": layers,
        "warnings": [
            {"code": "UNSUPPORTED_EFFECT", "layerId": "closing_meadow",
             "message": "The thin dark lines left between the meadow's strips are not drawn."},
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
