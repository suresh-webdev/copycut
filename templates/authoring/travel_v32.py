"""V32 city diary with a source-linked title matte and two continuous tile reveals."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from same_clip import apply as apply_same_clip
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
    (86, 100, "lunch_in_park", "wide", "people", "warm", "people"),
    (95, 109, "pub_facade_reveal", "wide", "scenery", "warm", "establishing"),
    # one clip with three jump cuts (115, 120, 129): linked in same_clip.py
    (109, 115, "sharing_a_drink", "medium", "people", "warm", "people"),
    (115, 120, "drink_second_beat", "medium", "people", "warm", "people"),
    (120, 129, "drink_third_beat", "medium", "people", "warm", "people"),
    (129, 140, "drink_fourth_beat", "medium", "people", "warm", "people"),
    (140, 153, "local_tshirt_display", "medium", "object", "neutral", "detail"),
    (153, 158, "local_design_detail", "medium", "object", "neutral", "detail"),
    (158, 171, "local_shoes_display", "medium", "object", "warm", "detail"),
    (171, 203, "outfit_change", "wide", "person", "neutral", "people"),
    (186, 217, "return_to_station_closer", "wide", "person", "saturated", "closer"),
)

# The two tile reveals, read frame by frame (each tile against the settled shot and against the
# frame before): columns, rows, and for each tile the first frame it shows the incoming shot.
# (the shot under a reveal ends on the frame the last tile covers it: 100 and 203)
REVEALS = {
    "pub_facade_reveal": (
        3, 3, {0: 95, 1: 96, 2: 96, 3: 97, 4: 98, 5: 99, 6: 100, 7: 100, 8: 100},
    ),
    "return_to_station_closer": (
        4, 3,
        {3: 186, 2: 187, 1: 189, 0: 191, 4: 192, 5: 194, 6: 195, 7: 197, 11: 199, 10: 200,
         9: 202, 8: 203},
    ),
}  # fmt: skip
# Some tiles arrive washed out for their first frame: the new shot under a white veil, fitted as
# (frame, tile) -> the veil's opacity (through it the reference also shows a fifth of the
# outgoing shot, which one layer cannot: flagged). The pub's last tile first shows one frame of
# other, dark footage (flagged; a dark tile stands in).
WASHES = {
    "pub_facade_reveal": {(96, 2): 0.52, (97, 3): 0.4, (100, 7): 0.49, (101, 8): 0.47},
    "return_to_station_closer": {
        (187, 2): 0.47, (192, 4): 0.35, (195, 6): 0.5, (200, 10): 0.5, (203, 8): 0.36,
    },
}  # fmt: skip
COVERS = {"pub_facade_reveal": {(100, 8): "#171D20"}}
# The pub is shown as nine tiles with thin black gaps (1.5 px of the reference's 1276 wide) that
# stay until the shot ends; the closing reveal has none.
GAPS = {"pub_facade_reveal": (109, 0.0012)}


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


# The reference lays an animated cartoon sticker over the lunch shot (frames 86-99). The drawing
# is someone's artwork and is not copied: a plain rounded shape of its colour stands in, in the
# box of the figure's body on each frame (x0, x1, y0, y1 of the frame, measured on its yellow).
STICKER = {
    86: (0.7571, 0.8621, 0.507, 0.8078), 87: (0.7578, 0.8605, 0.5111, 0.8064),
    88: (0.7586, 0.8582, 0.5125, 0.805), 89: (0.7586, 0.8558, 0.4875, 0.8064),
    90: (0.7586, 0.8527, 0.461, 0.8078), 91: (0.7555, 0.8511, 0.468, 0.8078),
    92: (0.7547, 0.8558, 0.4735, 0.8078), 93: (0.7547, 0.8597, 0.4819, 0.8078),
    94: (0.7539, 0.8636, 0.4875, 0.8078), 95: (0.7555, 0.866, 0.4903, 0.8078),
    96: (0.7571, 0.8683, 0.493, 0.8078), 97: (0.7571, 0.8746, 0.4916, 0.8078),
    98: (0.7555, 0.8793, 0.4903, 0.8078),
}  # fmt: skip


def yellow_sticker() -> dict[str, Any]:
    turn = [math.tau * i / 28 for i in range(28)]
    # a rounded shape between an ellipse and a box (|x|^2.6 + |y|^2.6 = 1)
    bend = [(math.cos(a), math.sin(a)) for a in turn]
    points = [
        [round(0.5 + math.copysign(abs(x) ** (2 / 2.6), x) / 2, 3),
         round(0.5 + math.copysign(abs(y) ** (2 / 2.6), y) / 2, 3)]
        for x, y in bend
    ]  # fmt: skip
    return {
        "id": "yellow_sticker", "type": "shape", "startMs": ms(86), "endMs": ms(100),
        "zIndex": 2, "fill": {"kind": "solid", "color": "#FADE00"},
        "geometry": {"fit": "cover", "keyframes": [
            {"tMs": ms(frame) - ms(86), "x": x0, "y": y0, "w": round(x1 - x0, 4),
             "h": round(y1 - y0, 4), "ease": "hold"}
            for frame, (x0, x1, y0, y1) in STICKER.items()
        ]},
        "clip": {"shape": "polygon", "points": points},
        "tracks": {"clipProgress": [{"tMs": 0, "v": 0.9999}]},
    }  # fmt: skip


def reveal_marks(name: str, cols: int, rows: int, shown: dict[int, int]) -> list[dict[str, Any]]:
    """A reveal's one-frame veils and covers over single tiles, and the gaps between its tiles
    (each piece from the frame the first tile beside it shows)."""

    def box(start: int, end: int, tag: str, colour: str, opacity: float, rect: tuple[float, ...]):
        x, y, w, h = (round(v, 5) for v in rect)
        return {
            "id": f"{name}_{tag}", "type": "shape", "startMs": ms(start), "endMs": ms(end),
            "zIndex": 4, "fill": {"kind": "solid", "color": colour},
            "geometry": {"keyframes": [{"tMs": 0, "x": x, "y": y, "w": w, "h": h}]},
            "tracks": {"opacity": [{"tMs": 0, "v": opacity}]},
        }  # fmt: skip

    cell = lambda tile: (tile % cols / cols, tile // cols / rows, 1 / cols, 1 / rows)  # noqa: E731
    marks = [
        box(frame, frame + 1, f"wash_{tile}", "#FFFFFF", opacity, cell(tile))
        for (frame, tile), opacity in WASHES.get(name, {}).items()
    ] + [
        box(frame, frame + 1, f"cover_{tile}", colour, 1, cell(tile))
        for (frame, tile), colour in COVERS.get(name, {}).items()
    ]
    if name in GAPS:
        end, width = GAPS[name]
        tall = width * 16 / 9  # the same thickness in the frame's height
        for tile, frame in shown.items():
            x, y, w, h = cell(tile)
            beside = {"left": (tile % cols, tile - 1, (x - width / 2, y, width, h)),
                      "top": (tile >= cols, tile - cols, (x, y - tall / 2, w, tall))}  # fmt: skip
            for side, (has, other, rect) in beside.items():
                if has:
                    first = min(frame, shown[other])
                    marks.append(box(first, end, f"gap_{side}_{tile}", "#000000", 1, rect))
    return marks


def template() -> dict[str, Any]:
    layers = []
    for start, end, name, shot, subject, mood, role in SHOTS:
        layer = region(name, start, end, shot, subject, mood, role)
        if name in REVEALS:
            cols, rows, shown = REVEALS[name]
            order = sorted(shown, key=lambda tile: (shown[tile], tile))
            layer.update(
                zIndex=3, clip={"shape": "tiles", "cols": cols, "rows": rows, "order": order}
            )
            layer["tracks"] = {
                "clipProgress": [
                    {"tMs": ms(frame) - ms(start), "ease": "hold",
                     "v": (sum(f <= frame for f in shown.values()) - 0.5) / len(order)}
                    for frame in sorted(set(shown.values()))
                ]
            }  # fmt: skip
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
    # The next shot's food shows three frames early over the train, cut out, in colour on the
    # first and as a negative on the other two (plain invert fits; read off frames 75-77).
    lead = region("food_lead", 75, 78, "detail", "food", "warm", "transition")
    lead.update(zIndex=11, cutout={"subject": "object", "continues": "street_food_reveal"})
    lead["tracks"] = {
        "invert": [
            {"tMs": 0, "v": 0, "ease": "hold"},
            {"tMs": ms(76) - ms(75), "v": 1, "ease": "hold"},
        ]
    }
    layers.append(lead)
    for name, (cols, rows, shown) in REVEALS.items():
        layers.extend(reveal_marks(name, cols, rows, shown))
    for name, anchor, start, end, white in (
        ("intro_silhouette", "night_platform_opener", 0, 7, True),
        ("intro_foreground", "night_platform_opener", 7, 43, False),
        ("concourse_silhouette", "daytime_train_approach", 57, 58, True),
        ("outfit_silhouette", "outfit_change", 170, 172, True),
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
             "message": "The reference's animated cartoon sticker is not copied: a plain shape "
                        "of its colour, place and size stands in."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "daytime_train_approach",
             "message": "The thin arcs, red boxes, figures and broken lettering drawn over this "
                        "shot follow points in the reference's own footage and are left out."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "pub_facade_reveal",
             "message": "Tiles that arrive washed out also show a little of the outgoing shot "
                        "in the reference, and the last tile first shows one frame of other "
                        "footage: a white veil and a dark tile stand in."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "return_to_station_closer",
             "message": "Tiles that arrive washed out also show a little of the outgoing shot "
                        "in the reference: a white veil alone stands in."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "intro_silhouette",
             "message": "Timed flat matte flashes approximate the detailed posterized subject."},
        ],
        "music": {"assetId": None, "beatsMs": []},
    }  # fmt: skip


if __name__ == "__main__":
    doc = template()
    apply_subject_boxes(doc, "travel_v32")
    apply_same_clip(doc, "travel_v32")
    validate_project(doc)
    output = Path(__file__).parents[1] / "travel_v32.json"
    output.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
