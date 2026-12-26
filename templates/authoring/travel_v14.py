"""V14 city rhythm with frame-timed red compositions and negative flashes at 24 fps."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from text_fits import apply as apply_text_fits
from travel_v10 import video

from copycut_schema import validate_project

FPS = 24
END = 355
RED = "#BC1200"
FULL = (0, 0, 1, 1)
INSET = (0.07, 0.09, 0.86, 0.82)
SHOTS = (
    (0, 4, "train_opener", "wide", "vehicle", "muted", "opener", FULL),
    (4, 14, "street_bridge_view", "wide", "scenery", "cool", "establishing", FULL),
    (14, 21, "city_in_motion", "wide", "scenery", "dark", "transition", FULL),
    (21, 28, "station_sign", "medium", "object", "warm", "detail", FULL),
    (28, 38, "city_title_establishing", "wide", "scenery", "neutral", "establishing", FULL),
    (41, 47, "camera_detail", "detail", "object", "dark", "detail", FULL),
    (51, 72, "cathedral_upward", "wide", "scenery", "cool", "establishing", FULL),
    (72, 82, "street_workers", "medium", "people", "warm", "people", FULL),
    (82, 92, "food_counter", "wide", "people", "saturated", "detail", FULL),
    (92, 98, "window_rows", "wide", "scenery", "warm", "detail", FULL),
    (98, 114, "walking_street_inset", "wide", "people", "saturated", "establishing", INSET),
    (114, 126, "bridge_over_water", "wide", "scenery", "cool", "establishing", FULL),
    (126, 142, "street_from_under_bridge", "wide", "scenery", "warm", "establishing", FULL),
    (142, 148, "train_platform", "wide", "people", "dark", "transition", FULL),
    (148, 157, "street_truck", "medium", "vehicle", "warm", "action", FULL),
    (157, 178, "food_vendor", "wide", "people", "saturated", "detail", FULL),
    (178, 187, "painted_street_sign", "detail", "object", "warm", "detail", FULL),
    (
        187,
        201,
        "park_and_tower_inset",
        "wide",
        "scenery",
        "cool",
        "establishing",
        (0.057, 0.067, 0.625, 0.87),
    ),
    (201, 212, "bridge_cables", "detail", "scenery", "cool", "detail", FULL),
    (212, 248, "park_wide", "wide", "people", "saturated", "establishing", FULL),
    (248, 267, "person_on_park_bench", "medium", "person", "warm", "people", FULL),
    (248, 264, "water_texture_panel", "detail", "scenery", "cool", "detail", (0.5, 0, 0.5, 1)),
    (272, 278, "lookout_inset", "wide", "people", "cool", "establishing", (0.11, 0.14, 0.79, 0.72)),
    (
        278,
        301,
        "bridge_street",
        "wide",
        "scenery",
        "cool",
        "establishing",
        (0.11, 0.14, 0.79, 0.72),
    ),
    (301, 311, "walking_crosswalk", "detail", "people", "warm", "detail", FULL),
    (311, 317, "cyclist_in_traffic", "medium", "person", "warm", "action", FULL),
    (317, 326, "tall_corner_building", "wide", "scenery", "warm", "establishing", FULL),
    (326, 332, "bicycles_crossing", "wide", "people", "warm", "action", FULL),
    (332, 338, "people_at_skyline", "wide", "people", "cool", "establishing", FULL),
    (338, 344, "city_street_from_below", "wide", "scenery", "warm", "transition", FULL),
    (344, 347, "busy_sidewalk", "medium", "people", "cool", "action", FULL),
    (347, 353, "car_in_city_closer", "wide", "vehicle", "dark", "closer", FULL),
)
# Measured on the reference (luma > 190 in the top, middle and lower bands, frame by frame):
# every flash is two fully bright frames, most one frame after the cut they mark; three light
# only the red bands (TOP, LOW) while the picture between them stays.
TOP, LOW = (0, 0, 1, 0.23), (0, 0.72, 1, 0.28)
FLASHES = (
    (2, 3, TOP),
    (3, 5, FULL),
    (13, 15, FULL),
    (18, 20, TOP),
    (18, 20, LOW),
    (20, 22, FULL),
    (50, 52, FULL),
    (70, 72, FULL),
    (112, 114, FULL),
    (162, 164, LOW),
    (167, 169, TOP),
    (246, 248, FULL),
    (286, 288, FULL),
    (330, 332, FULL),
    (350, 352, FULL),
)
# Seen frame by frame on the reference: the negative blinks (station 25 on, 26 off, 27 on; the
# bridge two frames each from 132) and the picture is black and white from the first negative
# frame, in full colour before it.
NEGATIVES = {
    "train_opener": ((0, 0), (2, 1)),
    "station_sign": ((21, 0), (25, 1), (26, 0), (27, 1)),
    "camera_detail": ((41, 0), (45, 1), (46, 0)),
    "street_from_under_bridge": ((126, 0), (132, 1), (134, 0), (136, 1), (138, 0), (140, 1)),
}


def ms(frame: int) -> int:
    return round(frame * 1000 / FPS)


def box_geometry(box: tuple[float, float, float, float]) -> dict[str, Any]:
    x, y, w, h = box
    return {"fit": "cover", "keyframes": [{"tMs": 0, "x": x, "y": y, "w": w, "h": h}]}


def plate(
    name: str, start: int, end: int, depth: int, color: str, box: tuple[float, float, float, float]
) -> dict[str, Any]:
    return {
        "id": name, "type": "shape", "startMs": ms(start), "endMs": ms(end), "zIndex": depth,
        "fill": {"kind": "solid", "color": color}, "geometry": box_geometry(box),
    }  # fmt: skip


def text_layer(
    name: str,
    start: int,
    end: int,
    words: str,
    x: float,
    y: float,
    size: float,
    color: str,
    font: str = "Impact",
) -> dict[str, Any]:
    return {
        "id": name, "type": "text", "text": words, "editable": True, "zIndex": 6,
        "startMs": ms(start), "endMs": ms(end), "position": {"x": x, "y": y},
        "style": {"fontFamily": font, "sizeRel": size, "weight": 900,
                  "color": color, "align": "center"},
    }  # fmt: skip


# Some negative frames are red where the negative is dark and white where it is light: a red
# layer blended as "screen" over the picture. (first frame, end): the frames whose share of red
# pixels is 0.28-0.42 (the plain negatives 2, 27, 132-133: none). The red is what the darkest
# parts turn (120-137, 19-41, 26-47 on frames 25, 45, 136, 140), less the negative's own black.
NEGATIVE_RED = "#78101A"
RED_NEGATIVES = ((25, 26), (45, 46), (136, 138), (140, 142))


def template() -> dict[str, Any]:
    layers = []
    for start, end, name, shot, subject, mood, role, box in SHOTS:
        layer = video(name, start, end, shot, subject, mood, role, box)
        layer.update(startMs=ms(start), endMs=ms(end), zIndex=1)
        layer["slot"]["signature"]["minContinuousMs"] = ms(end) - ms(start)
        if name in NEGATIVES:
            layer["tracks"] = {
                "grayscale": [
                    {"tMs": 0, "v": 0, "ease": "hold"},
                    {"tMs": ms(NEGATIVES[name][1][0]) - ms(start), "v": 1, "ease": "hold"},
                ],
                "invert": [
                    {"tMs": ms(frame) - ms(start), "v": value, "ease": "hold"}
                    for frame, value in NEGATIVES[name]
                ],
            }
        if name == "water_texture_panel":
            layer["zIndex"] = 2
        if name == "bridge_street":
            layer["geometry"]["keyframes"].extend(
                [{"tMs": ms(288) - ms(start), "x": 0, "y": 0, "w": 1, "h": 1}]
            )
        if name == "walking_crosswalk":
            layer["tracks"] = {"rotate": [{"tMs": 0, "v": -13}], "scale": [{"tMs": 0, "v": 1.25}]}
        layers.append(layer)

    for name, start, end, z, box in (
        ("red_half", 4, 9, 3, (0.5, 0, 0.5, 1)),
        ("red_square", 17, 20, 3, (0.25, 0.25, 0.5, 0.5)),
        ("walking_street_backing", 98, 114, 0, FULL),
        ("vendor_upper", 157, 167, 3, TOP),  # red until its flash at 167-168, then the picture
        ("vendor_lower", 157, 162, 3, LOW),  # red until its flash at 162-163
        ("manhattan_backing", 187, 201, 0, FULL),
        ("brooklyn_backing", 267, 288, 0, FULL),
        ("roof_bar", 335, 338, 3, (0, 0, 1, 0.5)),
        ("red_closer", 353, END, 3, FULL),
    ):
        layers.append(plate(name, start, end, z, RED, box))
    # The frame before the closing shot cuts in (346), its subject already stands there as a
    # white shape, where the closing shot's first frame has it, inside a red box (the same red,
    # blended the same way). Both measured on frame 346; the box is the reference's, around its car.
    outline = video("closer_outline", 346, 347, "wide", "vehicle", "dark", "closer", FULL)
    outline.update(
        startMs=ms(346), endMs=ms(347), zIndex=4,
        cutout={"subject": "object", "continues": "car_in_city_closer",
                "subjectBox": {"x": 0.168, "y": 0.389, "w": 0.722, "h": 0.389}},
        tracks={"brightness": [{"tMs": 0, "v": 0}], "invert": [{"tMs": 0, "v": 1}]},
    )  # fmt: skip
    outline["slot"]["signature"]["minContinuousMs"] = ms(347) - ms(346)
    box = plate("closer_box", 346, 347, 3, NEGATIVE_RED, (0.16, 0, 0.736, 0.786))
    box["blend"] = "screen"
    layers.extend([outline, box])
    # The same on the park inset's last two frames (199-200), with the inset's own sitter.
    inset = (0.057, 0.067, 0.625, 0.87)
    sitter = video("sitter_outline", 199, 201, "medium", "person", "dark", "transition", inset)
    sitter.update(
        startMs=ms(199), endMs=ms(201), zIndex=4,
        cutout={"subject": "person", "continues": "park_and_tower_inset",
                "subjectBox": {"x": 0.208, "y": 0.5, "w": 0.24, "h": 0.354}},
        tracks={"brightness": [{"tMs": 0, "v": 0}], "invert": [{"tMs": 0, "v": 1}]},
    )  # fmt: skip
    sitter["slot"]["signature"]["minContinuousMs"] = ms(201) - ms(199)
    sitter_box = plate("sitter_box", 199, 201, 3, NEGATIVE_RED, (0.203, 0.5, 0.26, 0.354))
    sitter_box["blend"] = "screen"
    layers.extend([sitter, sitter_box])
    for start, end in RED_NEGATIVES:
        tint = plate(f"negative_red_{start}", start, end, 2, NEGATIVE_RED, FULL)
        tint["blend"] = "screen"
        layers.append(tint)
    for start, end, box in FLASHES:
        part = "" if box == FULL else ("_top" if box == TOP else "_low")
        flash = plate(f"flash_{start}{part}", start, end, 9, "#FFF7E8", box)
        flash["tracks"] = {"opacity": [{"tMs": 0, "v": 0.85}]}  # both frames read near white
        layers.append(flash)
    # NEW YORK CITY: extra-condensed, in the bundled League Gothic, regular weight (it has no
    # bold), fitted on a render to the reference's ink: 0.057-0.945 x 0.061-0.312 (reference
    # 0.056-0.945 x 0.061-0.312). BROOKLYN: the reference's letters are heavier and wider than
    # League Gothic's and 2.4 times as tall as any face draws them; of the bundled faces drawn
    # onto its ink box, Impact's stand-in (Anton) shares most ink with it (0.78 against League
    # Gothic Condensed's 0.74). Size, place and stretch are in text_fits.json; cream as measured.
    title = text_layer(
        "title", 31, 51, "NEW YORK CITY", 0.499, 0.188, 0.335, RED, "League Gothic Semi Condensed"
    )
    brooklyn = text_layer(
        "brooklyn", 267, 272, "BROOKLYN", 0.498, 0.499, 0.194, "#FEFDEE", "Impact"
    )
    title["style"]["weight"] = 400
    brooklyn["style"]["letterSpacing"] = -0.05
    layers.extend(
        [
            title,
            text_layer("day_count", 31, 51, "02 DAYS", 0.12, 0.48, 0.058, RED, "Arial"),
            text_layer("filmed", 31, 51, "FILMED", 0.87, 0.48, 0.058, RED, "Arial"),
            text_layer("manhattan", 187, 201, "MANHATTAN", 0.84, 0.51, 0.045, "#F6E9D1", "Arial"),
            brooklyn,
        ]
    )
    monitor = plate("monitor_grid", 38, 41, 3, "#827258", FULL)
    monitor["fill"].update(kind="grid", cols=6, rows=4, width=0.004)
    layers.append(monitor)
    for start, end, angle in ((38, 41, 53), (47, 51, 110)):
        display = plate(f"monitor_glow_{start}", start, end, 4, "#6FE0CD", FULL)
        display["fill"] = {
            "kind": "gradient",
            "colors": ["#0D0909", "#53ADA4", "#AF441F", "#0D0909"],
            "angle": angle,
        }
        display["tracks"] = {"opacity": [{"tMs": 0, "v": 0.25}]}
        layers.append(display)
    return {
        "schemaVersion": "1.1", "id": "travel_v14", "kind": "template",
        "meta": {"title": "Two days in the city", "durationMs": ms(END), "fps": FPS,
                 "width": 1440, "height": 1080, "styleFamily": "city-red-editorial"},
        "background": {"type": "solid", "color": "#000000"},
        "provenance": {"createdBy": "hand"},
        "assets": [], "layers": layers,
        "warnings": [
            {"code": "FONT_APPROXIMATED", "layerId": "title",
             "message": "Display title and accompanying labels use approximate type."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "monitor_grid",
             "message": "Monitor glow stands in for the source's custom display graphics."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "street_from_under_bridge",
             "message": "The red boxes that mark parts of the bridge for two frames, and the "
                        "dashed lines and numbers drawn over this and other shots, are the "
                        "reference's own graphics and are left out."},
        ],
        "music": {"assetId": None, "beatsMs": []},
    }  # fmt: skip


if __name__ == "__main__":
    doc = template()
    apply_text_fits(doc, "travel_v14")
    validate_project(doc)
    output = Path(__file__).parents[1] / "travel_v14.json"
    output.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
