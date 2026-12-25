"""Hand-measured V10 reference. Frame numbers use a 30 fps timebase."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from same_clip import apply as apply_same_clip

from copycut_schema import validate_project

# The opening builds clockwise, then fills the two vacant center-row cells.
GRID = (
    (15, 0, 0, "sunset", "wide", "scenery", "warm"),
    (26, 1, 0, "birds", "wide", "scenery", "warm"),
    (33, 2, 0, "water_detail", "detail", "scenery", "cool"),
    (43, 2, 1, "fields", "wide", "scenery", "bright"),
    (52, 2, 2, "waterfront", "wide", "scenery", "bright"),
    (60, 1, 2, "coast", "wide", "scenery", "cool"),
    (69, 0, 2, "city_park", "wide", "scenery", "cool"),
    (77, 0, 1, "arch", "medium", "person", "warm"),
    (87, 1, 1, "mountains", "wide", "scenery", "cool"),
)

# The clean full-screen shots pick up the water, travel and sunset motifs introduced above.
SEQUENCE = (
    (122, "water_pov", "detail", "scenery", "cool", "opener"),
    (144, "pedestrian_approach", "wide", "person", "neutral", "establishing"),
    (169, "city_waterfront", "wide", "person", "warm", "establishing"),
    (192, "mountain_route", "wide", "scenery", "cool", "establishing"),
    (201, "alley", "wide", "scenery", "bright", "transition"),
    (209, "waterside_activity", "medium", "person", "cool", "action"),
    (218, "coast_dusk", "wide", "scenery", "warm", "establishing"),
    (227, "flowers", "detail", "object", "warm", "detail"),
    (245, "local_attraction", "wide", "person", "warm", "people"),
    (262, "sunset_detail", "detail", "object", "warm", "detail"),
    (272, "sunset_return", "wide", "scenery", "warm", "establishing"),
    (280, "birds_return", "wide", "scenery", "cool", "establishing"),
    (289, "water_pov_return", "detail", "scenery", "cool", "detail"),
    (297, "water_closer", "wide", "scenery", "cool", "closer"),
)
END_FRAME = 317


def ms(frame: int) -> int:
    return round(frame * 1000 / 30)


def video(
    name: str,
    start: int,
    end: int,
    shot: str,
    subject: str,
    mood: str,
    role: str,
    box: tuple[float, float, float, float] = (0, 0, 1, 1),
) -> dict[str, Any]:
    x, y, w, h = box
    return {
        "id": name, "type": "video_region", "startMs": ms(start), "endMs": ms(end),
        "geometry": {"fit": "cover", "keyframes": [
            {"tMs": 0, "x": x, "y": y, "w": w, "h": h, "ease": "hold"}
        ]},
        "slot": {"slotId": name, "source": None, "signature": {
            "shotType": shot, "subject": subject, "colorMood": mood, "role": role,
            "minContinuousMs": ms(end) - ms(start),
            "refFrames": [f"emb:ref/{name}_{point}" for point in ("start", "mid", "end")],
        }},
    }  # fmt: skip


def title(name: str, text: str, y: float, size: float, weight: int) -> dict[str, Any]:
    return {
        "id": name, "type": "text", "text": text, "editable": True, "zIndex": 10,
        "startMs": 0, "endMs": ms(122), "position": {"x": 0.5, "y": y},
        "style": {"fontFamily": "Arial", "sizeRel": size, "weight": weight,
                  "color": "#FFFFFF", "align": "center"},
    }  # fmt: skip


def template() -> dict[str, Any]:
    layers = [
        video(name, f, 96, shot, subject, mood, "opener", (c / 3, r / 3, 1 / 3, 1 / 3))
        for f, c, r, name, shot, subject, mood in GRID
    ]
    layers += [
        video(name, f, 122, "wide", subject, mood, "transition", (0, row / 3, 1, 1 / 3))
        for row, (f, name, subject, mood) in enumerate((
            (96, "roadside", "vehicle", "warm"),
            (105, "surfer", "person", "cool"),
            (113, "beach_walk", "person", "cool"),
        ))
    ]  # fmt: skip
    end_frames = [row[0] for row in SEQUENCE[1:]] + [END_FRAME]
    layers += [
        video(name, f, end, shot, subject, mood, role)
        for (f, name, shot, subject, mood, role), end in zip(SEQUENCE, end_frames, strict=True)
    ]
    layers += [
        title("title", "TRAVEL", 0.48, 0.071, 900),
        title("subtitle", "DUMP", 0.531, 0.043, 400),
    ]
    return {
        "schemaVersion": "1.1", "id": "travel_v10", "kind": "template",
        "meta": {"title": "Travel dump", "durationMs": ms(END_FRAME), "fps": 30,
                 "width": 1080, "height": 1920, "styleFamily": "collage-montage"},
        "background": {"type": "solid", "color": "#000000"},
        "provenance": {"createdBy": "hand"},
        "assets": [], "layers": layers, "warnings": [],
        "music": {"assetId": None, "beatsMs": []},
    }  # fmt: skip


if __name__ == "__main__":
    doc = template()
    apply_same_clip(doc, "travel_v10")
    validate_project(doc)
    output = Path(__file__).parents[1] / "travel_v10.json"
    output.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
