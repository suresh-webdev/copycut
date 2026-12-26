"""V13 clipped alpine lyric montage, measured from the 341-frame reference."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from same_clip import apply as apply_same_clip
from subject_boxes import apply as apply_subject_boxes
from text_fits import apply as apply_text_fits
from travel_v6 import RED, WHITE, title
from travel_v10 import ms, video

from copycut_schema import validate_project

END = 341
CUTS = (
    (0, "glacier_establishing", "extreme_wide", "scenery", "cool", "opener"),
    (34, "traveler_at_car", "medium", "person", "cool", "people"),
    (115, "snow_valley", "extreme_wide", "scenery", "cool", "establishing"),
    (131, "snow_summits_at_night", "extreme_wide", "scenery", "dark", "establishing"),
    (147, "lodge_fire", "wide", "people", "warm", "people"),
    (166, "ridge_walkers", "wide", "people", "bright", "people"),
    (187, "mountain_settlement", "wide", "scenery", "saturated", "establishing"),
    (210, "village_at_night", "extreme_wide", "scenery", "dark", "establishing"),
    (220, "traveler_above_town", "medium", "person", "cool", "people"),
    (233, "hikers_among_rocks", "wide", "people", "muted", "people"),
    (254, "traveler_on_rocky_slope", "medium", "person", "muted", "people"),
    (259, "river_plain", "extreme_wide", "scenery", "neutral", "establishing"),
    (264, "offroad_vehicle", "wide", "vehicle", "cool", "action"),
    (269, "motorcycle_perspective", "medium", "person", "muted", "action"),
    (274, "high_pass_marker", "wide", "people", "saturated", "detail"),
    (279, "valley_glimpse", "wide", "scenery", "warm", "transition"),
    (309, "friends_on_final_ledge", "medium", "people", "cool", "closer"),
)
# Measured per cell (share of its pixels changing): it arrives washed out for one frame (the start
# here), and the cells leave one per frame in the order they came, 95-102.
RING = (
    (53, 95, 0, 0, "last_light", "wide", "scenery"),
    (59, 96, 1, 0, "motorcycle_glance", "medium", "vehicle"),
    (64, 97, 2, 0, "gear_on_trail", "detail", "object"),
    (69, 98, 2, 1, "horse_path", "wide", "person"),
    (75, 99, 2, 2, "trail_flags", "detail", "object"),
    (80, 100, 1, 2, "ridge_clouds", "wide", "scenery"),
    (85, 101, 0, 2, "lodge_portrait", "medium", "person"),
    (90, 102, 0, 1, "trail_companions", "medium", "people"),
)
LOVE_CUES = (
    (207, "love", "Snell Roundhand", 400, WHITE),
    (220, "love", "Georgia", 900, RED),
    (225, "love", "Times New Roman", 700, WHITE),
    (233, "love", "Georgia", 700, WHITE),
    (239, "LOVE", "Chalkboard SE", 700, RED),
    (244, "love", "Snell Roundhand", 700, WHITE),
    (249, "love", "Georgia", 900, RED),
    (254, "love", "Times New Roman", 400, WHITE),
    (259, "love", "Georgia", 900, RED),
    (264, "LOVE", "Georgia", 400, WHITE),
    (269, "love", "Snell Roundhand", 700, RED),
    (274, "love", "Snell Roundhand", 700, WHITE),
    (279, "love", "Georgia", 900, RED),
    (282, "love", "Snell Roundhand", 700, WHITE),
    (294, "love", "Snell Roundhand", 700, RED),
)


SELFIE = (0.245, 0.25, 0.505, 0.5)


def template() -> dict[str, Any]:
    layers = [
        video(name, start, end, shot, subject, mood, role)
        for (start, name, shot, subject, mood, role), end in zip(
            CUTS, [row[0] for row in CUTS[1:]] + [END], strict=True
        )
    ]
    layers[0]["tracks"] = {
        "grayscale": [
            {"tMs": ms(f), "v": v, "ease": "hold"} for f, v in ((0, 0), (3, 1), (6, 0), (31, 1))
        ],
        "contrast": [
            {"tMs": ms(f), "v": v, "ease": "hold"} for f, v in ((0, 1), (3, 1.5), (6, 1), (31, 1.3))
        ],
    }
    # Fade to black measured on the reference's brightness (black at 339): it eases out from 325.
    layers[-1]["tracks"] = {"opacity": [
        {"tMs": ms(frame) - ms(309), "v": v}
        for frame, v in ((325, 1), (327, 0.96), (329, 0.88), (331, 0.77), (333, 0.62),
                         (335, 0.43), (337, 0.22), (339, 0))
    ]}  # fmt: skip
    for start, end, col, row, name, shot, subject in RING:
        tile = video(
            name, start, end, shot, subject, "cool", "detail", (col / 3, row / 3, 1 / 3, 1 / 3)
        )
        tile["zIndex"] = 1
        layers.append(tile)
    lodge = next(layer for layer in layers if layer["id"] == "lodge_fire")
    lodge["tracks"] = {
        "grayscale": [
            {"tMs": 0, "v": 0, "ease": "hold"},
            {"tMs": ms(164) - ms(147), "v": 1, "ease": "hold"},
        ]
    }
    for start, end, name, shot, subject, box in (
        (225, 233, "snow_detail_window", "wide", "scenery", (0.15, 0.13, 0.70, 0.70)),
        # a second, smaller picture inside the snow window for its last two frames
        (231, 233, "selfie_window", "medium", "person", SELFIE),
        (239, 254, "statue_color_strip", "medium", "object", (2 / 3, 0, 1 / 3, 1)),
        (244, 254, "traveler_in_center_strip", "medium", "person", (1 / 3, 0, 1 / 3, 1)),
        (249, 254, "hillside_left_strip", "wide", "scenery", (0, 0, 1 / 3, 1)),
    ):
        panel = video(name, start, end, shot, subject, "cool", "transition", box)
        panel["zIndex"] = 3 if name == "selfie_window" else 2
        layers.append(panel)
    goodbye = video("friends_inset", 284, 309, "medium", "people", "muted", "people")
    goodbye.update(
        zIndex=3,
        mask={
            "keyframes": [
                {"tMs": 0, "x": 0.22, "y": 0.22, "w": 0.56, "h": 0.56, "ease": "hold"},
                {
                    "tMs": ms(294) - ms(284),
                    "x": 0.08,
                    "y": 0.06,
                    "w": 0.84,
                    "h": 0.88,
                    "ease": "hold",
                },
            ]
        },
    )
    goodbye["tracks"] = {"grayscale": [{"tMs": 0, "v": 1}]}
    layers.append(goodbye)
    for name, start, end, anchor, depth, white in (
        ("car_preveal", 31, 34, "traveler_at_car", 7, True),
        ("car_in_front_of_lyric", 34, 56, "traveler_at_car", 7, False),
        ("inset_subject_flash", 282, 284, "friends_inset", 7, True),
        # the walkers and their hill, white, over the lodge's last two frames
        ("ridge_preveal", 164, 166, "ridge_walkers", 7, True),
        # the selfie's subject, white, in its window two frames before the picture
        ("selfie_flash", 229, 231, "selfie_window", 4, True),
        # The night summits show two frames early as a white shape over the valley and THE,
        # then stand in front of MOON for their whole shot.
        ("summits_preveal", 129, 131, "snow_summits_at_night", 7, True),
        ("summits_in_front_of_lyric", 131, 147, "snow_summits_at_night", 7, False),
    ):
        kinds = {
            "friends_inset": "people",
            "snow_summits_at_night": "foreground",
            "ridge_walkers": "foreground",
        }
        people = kinds.get(anchor, "person")
        label = "scenery" if people == "foreground" else people
        box = SELFIE if anchor == "selfie_window" else (0, 0, 1, 1)
        overlay = video(name, start, end, "medium", label, "neutral", "transition", box)
        overlay.update(zIndex=depth, cutout={"subject": people, "continues": anchor})
        if white:
            overlay["tracks"] = {"brightness": [{"tMs": 0, "v": 0}], "invert": [{"tMs": 0, "v": 1}]}
        layers.append(overlay)
    layers.extend(
        [
            # fitted on a render to the reference's ink (x 0.310-0.687, y 0.453-0.614)
            title("take", 14, 34, "TAKE", RED, 0.23, "Georgia", y=0.534),
            title("me", 34, 56, "ME", WHITE, 0.26, "Georgia", y=0.36),
            title("to", 56, 104, "TO", WHITE, 0.23, "Georgia", y=0.56),
            title("the", 115, 131, "THE", RED, 0.23, "Georgia"),
            title("moon", 131, 147, "MOON", WHITE, 0.23, "Georgia", y=0.42),
            title("where_white", 147, 149, "WHERE", WHITE, 0.1201, "Georgia", x=0.4225, y=0.5185),
            title("where_red", 149, 164, "WHERE", RED, 0.12, "Georgia"),
            # WE joins WHERE; its E stands behind a person (not built)
            title("we", 156, 164, "WE", WHITE, 0.1201, "Georgia", x=0.659, y=0.5185),
            title("both_white", 164, 166, "BOTH", WHITE, 0.125, "Georgia", y=0.529),
            # size and place from the reference's ink box (frame 172)
            title("both", 166, 187, "BOTH", RED, 0.125, "Georgia", y=0.529),
            title("fall", 187, 194, "FALL", WHITE, 0.17, "Georgia"),
            title("fall_in", 194, 207, "FALL IN", WHITE, 0.17, "Georgia"),
        ]
    )
    layers.extend(
        title(f"love_{start}", start, end, word, color, 0.23, font, weight)
        for (start, word, font, weight, color), end in zip(
            LOVE_CUES, [row[0] for row in LOVE_CUES[1:]] + [309], strict=True
        )
    )
    return {
        "schemaVersion": "1.1", "id": "travel_v13", "kind": "template",
        "meta": {"title": "The high country", "durationMs": ms(END), "fps": 30,
                 "width": 1920, "height": 1080, "styleFamily": "alpine-lyric-collage"},
        "background": {"type": "solid", "color": "#000000"},
        "provenance": {"createdBy": "hand"},
        "assets": [], "layers": layers,
        "warnings": [
            {"code": "FONT_APPROXIMATED", "layerId": "take",
             "message": "Editable faces approximate the title's display lettering."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "car_preveal",
             "message": "Matte follows a matched subject; the vehicle foreground is approximate."},
        ],
        "music": {"assetId": None, "beatsMs": []},
    }  # fmt: skip


if __name__ == "__main__":
    doc = template()
    apply_text_fits(doc, "travel_v13")
    apply_subject_boxes(doc, "travel_v13")
    apply_same_clip(doc, "travel_v13")
    validate_project(doc)
    output = Path(__file__).parents[1] / "travel_v13.json"
    output.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
