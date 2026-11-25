"""V32 city diary with a source-linked title matte and two continuous tile reveals."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from subject_boxes import apply as apply_subject_boxes
from travel_v6 import title
from travel_v10 import video

from copycut_schema import validate_project

FPS = 24
END = 269
SHOTS = (
    (0, 43, "night_platform_opener", "wide", "person", "saturated", "opener"),
    (43, 45, "reflective_transit_detail", "medium", "person", "dark", "transition"),
    (45, 47, "rail_car_interior", "wide", "scenery", "cool", "transition"),
    (47, 49, "getting_ready", "wide", "person", "muted", "people"),
    (49, 51, "shoe_detail", "detail", "object", "saturated", "detail"),
    (51, 53, "planning_the_route", "medium", "person", "muted", "people"),
    (53, 55, "street_level_transit", "wide", "people", "saturated", "action"),
    (55, 58, "platform_concourse", "extreme_wide", "people", "warm", "establishing"),
    (58, 78, "daytime_train_approach", "wide", "person", "saturated", "action"),
    (78, 86, "street_food_reveal", "medium", "food", "warm", "detail"),
    (86, 103, "lunch_in_park", "wide", "people", "warm", "people"),
    (95, 109, "pub_facade_reveal", "wide", "scenery", "warm", "establishing"),
    (109, 140, "sharing_a_drink", "medium", "people", "warm", "people"),
    (140, 153, "local_tshirt_display", "medium", "object", "neutral", "detail"),
    (153, 158, "local_design_detail", "medium", "object", "neutral", "detail"),
    (158, 171, "local_shoes_display", "medium", "object", "warm", "detail"),
    (171, 205, "outfit_change", "wide", "person", "neutral", "people"),
    (186, 217, "return_to_station_closer", "wide", "person", "saturated", "closer"),
)

REVEALS = {
    "pub_facade_reveal": (
        3,
        3,
        (0, 1, 2, 3, 4, 5, 6, 7, 8),
        ((95, 1), (96, 2), (97, 3), (98, 5), (99, 6), (100, 7), (101, 8), (103, 9)),
    ),
    "return_to_station_closer": (
        4,
        3,
        (3, 2, 1, 0, 4, 5, 6, 7, 11, 10, 9, 8),
        (
            (186, 1),
            (188, 2),
            (190, 3),
            (191, 4),
            (193, 5),
            (194, 6),
            (196, 7),
            (198, 8),
            (199, 9),
            (201, 10),
            (202, 11),
            (204, 12),
        ),
    ),
}


def ms(frame: int) -> int:
    return round(frame * 1000 / FPS)


def region(
    name: str,
    start: int,
    end: int,
    shot: str,
    subject: str,
    mood: str,
    role: str,
) -> dict[str, Any]:
    layer = video(name, start, end, shot, subject, mood, role)
    layer.update(startMs=ms(start), endMs=ms(end))
    layer["slot"]["signature"]["minContinuousMs"] = ms(end) - ms(start)
    return layer


def caption(
    name: str,
    start: int,
    end: int,
    words: str,
    color: str,
    size: float,
    font: str,
    x: float = 0.5,
    y: float = 0.5,
) -> dict[str, Any]:
    text = title(name, start, end, words, color, size, font, 900, x=x, y=y)
    text.update(startMs=ms(start), endMs=ms(end), zIndex=10)
    return text


def yellow_sticker() -> dict[str, Any]:
    return {
        "id": "yellow_sticker", "type": "shape", "startMs": ms(86), "endMs": ms(101),
        "zIndex": 2, "fill": {"kind": "solid", "color": "#FBD000"},
        "geometry": {"fit": "cover", "keyframes": [
            {"tMs": 0, "x": 0.72, "y": 0.52, "w": 0.14, "h": 0.35}
        ]},
        "clip": {"shape": "polygon", "points": [
            [0.28, 0.22], [0.42, 0.09], [0.57, 0.04], [0.77, 0.12], [0.84, 0.34],
            [0.84, 0.54], [0.94, 0.73], [0.84, 0.90], [0.68, 0.91], [0.57, 0.85],
            [0.46, 0.95], [0.29, 0.9], [0.25, 0.78], [0.16, 0.68], [0.23, 0.51],
        ]},
        "tracks": {"clipProgress": [{"tMs": 0, "v": 0.999}]},
    }  # fmt: skip


def template() -> dict[str, Any]:
    layers = []
    for start, end, name, shot, subject, mood, role in SHOTS:
        layer = region(name, start, end, shot, subject, mood, role)
        if name in REVEALS:
            cols, rows, order, steps = REVEALS[name]
            layer.update(
                zIndex=3, clip={"shape": "tiles", "cols": cols, "rows": rows, "order": list(order)}
            )
            layer["tracks"] = {
                "clipProgress": [
                    {"tMs": ms(frame) - ms(start), "v": (count - 0.5) / len(order), "ease": "hold"}
                    for frame, count in steps
                ]
            }
        layers.append(layer)
    # fitted on a render to the reference's red ink (vlog_0: x 0.223-0.772, y 0.384-0.625;
    # vlog_36 sits a little left and lower): narrower than plain Impact, so spacing -0.055
    for start, end, color, x, y in (
        (0, 14, "#EF180B", 0.495, 0.504),
        (14, 25, "#101010", 0.495, 0.504),
        (25, 36, "#FCFCF7", 0.495, 0.504),
        (36, 43, "#EF180B", 0.487, 0.517),
    ):
        vlog = caption(f"vlog_{start}", start, end, "VLOG 002", color, 0.293, "Impact", x=x, y=y)
        vlog["style"]["letterSpacing"] = -0.055
        layers.append(vlog)
    layers.extend(
        [
            caption("location", 0, 43, "LONDON", "#F4F3EF", 0.046, "Arial", x=0.114),
            caption("camera", 0, 43, "LUMIX GH7", "#F4F3EF", 0.046, "Arial", x=0.891),
            caption("closing_title", 217, END, "VLOG 002", "#F7F4EF", 0.092, "Impact"),
            yellow_sticker(),
        ]
    )
    for name, anchor, start, end, white in (
        ("intro_silhouette", "night_platform_opener", 0, 7, True),
        ("intro_foreground", "night_platform_opener", 7, 43, False),
        ("concourse_silhouette", "daytime_train_approach", 57, 58, True),
        ("outfit_silhouette", "outfit_change", 170, 173, True),
    ):
        matte = region(name, start, end, "medium", "person", "neutral", "transition")
        matte.update(zIndex=11, cutout={"subject": "person", "continues": anchor})
        if white:
            matte["tracks"] = {"brightness": [{"tMs": 0, "v": 0}], "invert": [{"tMs": 0, "v": 1}]}
        if name == "intro_silhouette":
            matte["tracks"]["opacity"] = [
                {"tMs": ms(f), "v": 1 if f % 2 == 0 else 0, "ease": "hold"} for f in range(7)
            ]
        layers.append(matte)
    return {
        "schemaVersion": "1.1", "id": "travel_v32", "kind": "template",
        "meta": {"title": "City diary 002", "durationMs": ms(END), "fps": FPS,
                 "width": 1920, "height": 1080, "styleFamily": "city-diary-tile-reveal"},
        "background": {"type": "solid", "color": "#000000"},
        "provenance": {"createdBy": "hand"},
        "assets": [], "layers": layers,
        "warnings": [
            {"code": "FONT_APPROXIMATED", "layerId": "vlog_0",
             "message": "The condensed display type and side labels use editable substitutes."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "yellow_sticker",
             "message": "The sticker uses a vector substitute. The shoe graphic is omitted."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "intro_silhouette",
             "message": "Timed flat matte flashes approximate the detailed posterized subject."},
        ],
        "music": {"assetId": None, "beatsMs": []},
    }  # fmt: skip


if __name__ == "__main__":
    doc = template()
    apply_subject_boxes(doc, "travel_v32")
    validate_project(doc)
    output = Path(__file__).parents[1] / "travel_v32.json"
    output.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
