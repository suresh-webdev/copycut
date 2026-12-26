"""Hand-measured V6 alpine lyric edit, using the reference's 681 video frames."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from same_clip import apply as apply_same_clip
from subject_boxes import apply as apply_subject_boxes
from text_fits import apply as apply_text_fits
from travel_v10 import ms, video

from copycut_schema import validate_project

END = 681
RED = "#DF0909"
WHITE = "#F7F6EB"
# Six words show the negative of the picture under them (violet over grass, brown over sky,
# cream over a navy vest): pure white letters in a difference blend.
NEGATIVE = "#FFFFFF"

# V6 is encoded at 29.97 fps. Use the supported 30 fps project timebase to preserve frame indices.
SHOTS = (
    (0, "valley_opener", "extreme_wide", "scenery", "cool", "opener"),
    (31, "ridge_traveler", "wide", "person", "warm", "establishing"),
    (116, "river_from_bank", "wide", "scenery", "cool", "establishing"),
    (128, "mountain_shop_portrait", "medium", "person", "saturated", "people"),
    (147, "layered_ridges", "extreme_wide", "scenery", "muted", "establishing"),
    (167, "evening_valley", "wide", "scenery", "dark", "establishing"),
    (187, "windshield_charm", "detail", "object", "cool", "detail"),
    (220, "forest_upward", "wide", "scenery", "cool", "establishing"),
    (234, "rocky_lake_approach", "wide", "scenery", "cool", "transition"),
    (254, "leaves_in_silhouette", "detail", "scenery", "dark", "detail"),
    (259, "dusk_valley_silhouette", "wide", "scenery", "dark", "transition"),
    (264, "forest_path", "wide", "scenery", "cool", "transition"),
    (269, "valley_reprise", "wide", "scenery", "bright", "transition"),
    (274, "leaves_at_dusk", "detail", "scenery", "dark", "detail"),
    (279, "trees_against_clouds", "wide", "scenery", "neutral", "transition"),
    (284, "traveler_against_sky", "medium", "person", "cool", "people"),
    (289, "traveler_by_lodge", "medium", "person", "cool", "people"),
    (294, "alpine_waterline", "wide", "scenery", "saturated", "transition"),
    (299, "distant_view_through_glass", "wide", "scenery", "muted", "transition"),
    (304, "mountain_flank", "wide", "scenery", "cool", "transition"),
    (309, "road_through_window", "wide", "scenery", "dark", "transition"),
    (314, "open_mountain_road", "wide", "scenery", "cool", "transition"),
    (319, "valley_from_window", "wide", "scenery", "neutral", "transition"),
    (323, "clouds_through_window", "wide", "scenery", "muted", "transition"),
    (329, "trail_flora", "detail", "scenery", "dark", "detail"),
    (334, "snowline", "wide", "scenery", "cool", "establishing"),
    (339, "grazing_herd", "wide", "animal", "warm", "detail"),
    (351, "window_passenger", "medium", "person", "bright", "people"),
    (363, "sun_backlit_traveler", "medium", "person", "cool", "people"),
    (392, "landscape_through_windshield", "wide", "scenery", "dark", "action"),
    (416, "market_doorway", "medium", "person", "saturated", "people"),
    (451, "snowy_range_through_windshield", "wide", "scenery", "cool", "establishing"),
    (529, "forest_rail_closer", "wide", "scenery", "cool", "closer"),
)

# The center cell remains the underlying traveler shot while the outer cells assemble around it.
# Measured per cell (share of its pixels changing): it arrives washed out for one frame (the start
# here), and the cells leave one per frame in the order they came, 95-102.
RING = (
    (54, 95, 0, 0, "window_trim"),
    (59, 96, 1, 0, "roadside_basin"),
    (64, 97, 2, 0, "water_over_stones"),
    (69, 98, 2, 1, "lake_window"),
    (75, 99, 2, 2, "cloudbank"),
    (80, 100, 1, 2, "roadside_building"),
    (85, 101, 0, 2, "riverbank"),
    (90, 102, 0, 1, "tree_window"),
)

LOVE_CUES = (
    (207, "Love", "Snell Roundhand", 400, 0.18),
    (220, "Love", "Georgia", 400, 0.22),
    (225, "Love", "Georgia", 900, 0.26),
    (229, "Love", "Snell Roundhand", 400, 0.18),
    (234, "LOVE", "Impact", 900, 0.22),
    (239, "Love", "Snell Roundhand", 400, 0.22),
    (244, "Love", "Georgia", 900, 0.23),
    (249, "Love", "Georgia", 900, 0.24),
    (254, "Love", "Times New Roman", 900, 0.20),
    (259, "LOVE", "Georgia", 400, 0.20),
    (264, "LOVE", "Georgia", 400, 0.17),
    (269, "Love", "Arial", 900, 0.23),
    (274, "LOVE", "Impact", 900, 0.18),
    (279, "LOVE", "Georgia", 400, 0.22),
    (284, "Love", "Georgia", 900, 0.21),
    (289, "Love", "Times New Roman", 900, 0.19),
    (294, "LOVE", "Impact", 900, 0.22),
    (299, "Love", "Snell Roundhand", 400, 0.22),
    (304, "Love", "Georgia", 900, 0.23),
    (309, "Love", "Georgia", 900, 0.24),
    (314, "Love", "Times New Roman", 900, 0.20),
    (319, "LOVE", "Georgia", 400, 0.22),
    (323, "LOVE", "Georgia", 400, 0.20),
    (329, "Love", "Arial", 900, 0.23),
    (334, "LOVE", "Impact", 900, 0.18),
)


def title(
    name: str,
    start: int,
    end: int,
    words: str,
    color: str,
    size: float,
    font: str = "Times New Roman",
    weight: int = 700,
    x: float = 0.5,
    y: float = 0.5,
) -> dict[str, Any]:
    return {
        "id": name, "type": "text", "text": words, "editable": True, "zIndex": 5,
        "startMs": ms(start), "endMs": ms(end), "position": {"x": x, "y": y},
        "style": {"fontFamily": font, "sizeRel": size, "weight": weight,
                  "color": color, "align": "center"},
        **({"blend": "difference"} if color == NEGATIVE else {}),
    }  # fmt: skip


def template() -> dict[str, Any]:
    layers = [
        video(name, start, end, shot, subject, mood, role)
        for (start, name, shot, subject, mood, role), end in zip(
            SHOTS, [row[0] for row in SHOTS[1:]] + [END], strict=True
        )
    ]
    # The opener flickers two frames at a time (frames 0-12, each fitted as a colour transform
    # of frame 1): picture, black, grey negative, black, colour negative, black. The peak stays
    # as it is through all of it (`valley_peak`).
    layers[0]["tracks"] = {
        prop: [{"tMs": ms(frame), "v": value, "ease": "hold"} for frame, value in keys]
        for prop, keys in (
            ("opacity", ((0, 1), (2, 0), (4, 1), (6, 0), (8, 1), (10, 0), (12, 1))),
            ("invert", ((0, 0), (4, 1), (10, 0))),
            ("grayscale", ((0, 0), (4, 1), (8, 0))),
        )
    }
    # Two shots enter as a grey negative for two frames (the portrait, 128-129: luma = 227 -
    # 0.68 x the colour frame's; the lake, 294-295: 237 - 0.87 x); brightness then contrast
    # then invert reproduce it in the renderer's order.
    for name, bright, contrast in (
        ("mountain_shop_portrait", 0.872, 0.78),
        ("alpine_waterline", 1.02, 0.86),
    ):
        entering = next(la for la in layers if la["id"] == name)
        entering["tracks"] = {
            prop: [{"tMs": 0, "v": on, "ease": "hold"}, {"tMs": ms(2), "v": off}]
            for prop, on, off in (("brightness", bright, 1), ("contrast", contrast, 1),
                                  ("invert", 1, 0), ("grayscale", 1, 0))
        }  # fmt: skip
    # The mountain flank turns negative for its last two frames (307-308, correlation -0.98
    # with the frame before), then the road cuts in at 309 with the next lettering.
    flank = next(la for la in layers if la["id"] == "mountain_flank")
    flank["tracks"] = {"invert": [
        {"tMs": ms(frame) - ms(304), "v": value, "ease": "hold"}
        for frame, value in ((304, 0), (307, 1))
    ]}  # fmt: skip
    layers[-1]["tracks"] = {"opacity": [
        {"tMs": ms(664) - ms(529), "v": 1}, {"tMs": ms(680) - ms(529), "v": 0},
    ]}  # fmt: skip
    for start, end, col, row, name in RING:
        layer = video(
            name,
            start,
            end,
            "wide",
            "scenery",
            "neutral",
            "detail",
            (col / 3, row / 3, 1 / 3, 1 / 3),
        )
        layer["zIndex"] = 1
        layers.append(layer)
    for name, start, end, box in (
        ("forest_inset_ridge", 225, 234, (0.07, 0.12, 0.86, 0.72)),
        ("forest_inset_traveler", 229, 234, (0.15, 0.18, 0.70, 0.64)),
        ("valley_strip_right", 239, 254, (2 / 3, 0, 1 / 3, 1)),
        ("valley_strip_middle", 244, 254, (1 / 3, 0, 1 / 3, 1)),
        ("valley_strip_left", 249, 254, (0, 0, 1 / 3, 1)),
    ):
        subject = "person" if name == "forest_inset_traveler" else "scenery"
        layer = video(name, start, end, "wide", subject, "cool", "transition", box)
        layer["zIndex"] = 2 if name == "forest_inset_traveler" else 1
        layers.append(layer)
    silhouette = video(
        "forest_traveler_silhouette",
        229,
        234,
        "medium",
        "person",
        "cool",
        "people",
        (0.15, 0.18, 0.70, 0.64),
    )
    silhouette.update(zIndex=4, cutout={"subject": "person", "continues": "forest_inset_traveler"})
    silhouette["tracks"] = {
        "brightness": [{"tMs": 0, "v": 0}],
        "invert": [{"tMs": 0, "v": 1}],
    }
    layers.append(silhouette)
    # The traveler against the sky turns into a grey negative on 284, 286 and 288 (about
    # 247 - 0.9 x luma inside the figure) while the sky stays as it is.
    flicker = video("sky_traveler_negative", 284, 289, "medium", "person", "cool", "people")
    flicker.update(zIndex=4, cutout={"subject": "person", "continues": "traveler_against_sky"})
    flicker["tracks"] = {
        "opacity": [{"tMs": ms(284 + step) - ms(284), "v": 1 - step % 2, "ease": "hold"}
                    for step in range(5)],
        **{prop: [{"tMs": 0, "v": value}] for prop, value in (
            ("brightness", 0.96), ("contrast", 0.94), ("invert", 1), ("grayscale", 1))},
    }  # fmt: skip
    layers.append(flicker)
    # TAKE stands behind the opener's peak and ME / TO behind the traveler, for the whole of
    # each shot. The cell under the traveler (80-100) covers the legs.
    peak = video("valley_peak", 0, 31, "extreme_wide", "scenery", "cool", "opener")
    peak.update(zIndex=6, cutout={"subject": "object", "continues": "valley_opener"})
    walker = video("ridge_traveler_front", 31, 116, "wide", "person", "warm", "establishing")
    walker.update(zIndex=6, cutout={"subject": "person", "continues": "ridge_traveler"})
    walker["mask"] = {"keyframes": [
        {"tMs": ms(frame) - ms(31), "x": 0, "y": 0, "w": 1, "h": height, "ease": "hold"}
        for frame, height in ((31, 1), (80, 2 / 3), (100, 1))
    ]}  # fmt: skip
    layers.extend([peak, walker])
    layers.extend(
        [
            title("take", 0, 31, "TAKE", RED, 0.39, y=0.40),
            # ME gives way to TO at 54 and Fall to the script Love at 207; "In" leads Fall in
            # at 201 (frame by frame on the reference, 2026-11-26)
            title("me", 31, 54, "ME", WHITE, 0.16),
            title("to", 54, 116, "TO", WHITE, 0.16),
            title("the", 116, 127, "THE", WHITE, 0.20),
            title("moon", 128, 167, "MOON", WHITE, 0.22),
            title("where", 147, 187, "Where", WHITE, 0.085, x=0.325),
            title("both", 167, 187, "Both", RED, 0.30),
            title("we", 167, 187, "We", WHITE, 0.085, x=0.65),
            title("fall", 187, 207, "Fall", RED, 0.32),
            title("in", 201, 207, "In", WHITE, 0.06, x=0.38, y=0.415),
            title("my", 339, 351, "MY", NEGATIVE, 0.21),
            title("minds", 351, 363, "Minds", NEGATIVE, 0.23, "Georgia", 400),
            title("awake", 363, 392, "AWAKE", NEGATIVE, 0.25),
            title("i", 392, 416, "I", NEGATIVE, 0.23),
            title("feel", 416, 451, "FEEL", NEGATIVE, 0.26),
            title("so", 451, 529, "SO", NEGATIVE, 0.22),
            title("alive", 529, 680, "ALIVE", RED, 0.39),
        ]
    )
    layers[-1]["tracks"] = {"opacity": [
        {"tMs": ms(664) - ms(529), "v": 1}, {"tMs": ms(680) - ms(529), "v": 0},
    ]}  # fmt: skip
    layers.extend(
        title(f"love_{start}", start, end, words, RED, size, font, weight)
        for (start, words, font, weight, size), end in zip(
            LOVE_CUES, [row[0] for row in LOVE_CUES[1:]] + [339], strict=True
        )
    )
    return {
        "schemaVersion": "1.1", "id": "travel_v6", "kind": "template",
        "meta": {"title": "Alpine road and lyric montage", "durationMs": ms(END), "fps": 30,
                 "width": 1920, "height": 1080, "styleFamily": "lyric-road-montage"},
        "background": {"type": "solid", "color": "#000000"},
        "provenance": {"createdBy": "hand"},
        "assets": [], "layers": layers,
        "warnings": [
            {"code": "FONT_APPROXIMATED", "layerId": "take",
             "message": "Editable fonts approximate the condensed and changing lyric lettering."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "forest_inset_traveler",
             "message": "Color flashes and the edges of the white silhouette are approximate."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "window_trim",
             "message": "The cells' washed-out first frame and mixed grades are approximate."},
        ],
        "music": {"assetId": None, "beatsMs": []},
    }  # fmt: skip


if __name__ == "__main__":
    doc = template()
    apply_text_fits(doc, "travel_v6")
    apply_subject_boxes(doc, "travel_v6")
    apply_same_clip(doc, "travel_v6")
    validate_project(doc)
    output = Path(__file__).parents[1] / "travel_v6.json"
    output.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
