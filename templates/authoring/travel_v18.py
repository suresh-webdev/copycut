"""V18 portrait inset with title occlusion, flashes, thirds and a snow walk ending."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from same_clip import apply as apply_same_clip
from subject_boxes import apply as apply_subject_boxes
from text_fits import apply as apply_text_fits
from travel_v6 import title
from travel_v10 import ms, video
from travel_v15 import leads

from copycut_schema import validate_project

END = 362
Y = 435 / 1280
HEIGHT = (844 - 435) / 1280
INSET = (0, Y, 1, HEIGHT)
OPENING = (
    (0, "wide_valley_road", "wide", "scenery", "cool"),
    (4, "river_and_village", "wide", "scenery", "cool"),
    (8, "warm_courtyard", "wide", "scenery", "warm"),
    (12, "bridge_cars", "wide", "vehicle", "neutral"),
    (16, "roof_in_woods", "wide", "scenery", "dark"),
    (20, "sunny_green_hills", "wide", "scenery", "warm"),
    (24, "tall_corner_facade", "wide", "scenery", "cool"),
    (28, "object_in_trees", "medium", "object", "saturated"),
    (32, "night_statue", "medium", "object", "cool"),
    (36, "traveler_in_snow", "wide", "person", "muted"),
    (40, "sleeping_dog", "medium", "animal", "neutral"),
    (44, "yak_in_snow", "medium", "animal", "saturated"),
    (48, "temple_exterior", "wide", "scenery", "warm"),
    (52, "temple_interior", "wide", "scenery", "warm"),
    (56, "temple_walkers", "wide", "people", "warm"),
    (60, "large_clouds", "extreme_wide", "scenery", "cool"),
    (64, "sunrise_at_buildings", "wide", "scenery", "warm"),
    (68, "pasture_and_snowline", "wide", "scenery", "cool"),
    (72, "trail_flags_in_wind", "wide", "object", "muted"),
    (76, "roof_and_forested_hills", "wide", "scenery", "cool"),
    (80, "night_commerce", "wide", "scenery", "dark"),
    (84, "valley_at_blue_hour", "wide", "scenery", "dark"),
)
# What of each opening shot shows two frames ahead of its cut, over the shot before.
LEADS = {
    "river_and_village": "foreground", "warm_courtyard": "object", "bridge_cars": "object",
    "roof_in_woods": "object", "sunny_green_hills": "foreground",
    "tall_corner_facade": "object", "object_in_trees": "object", "night_statue": "object",
    "traveler_in_snow": "person", "sleeping_dog": "object", "yak_in_snow": "object",
    "temple_exterior": "object", "temple_interior": "object", "temple_walkers": "people",
    "large_clouds": "foreground", "sunrise_at_buildings": "object",
    "pasture_and_snowline": "foreground", "trail_flags_in_wind": "foreground",
    "roof_and_forested_hills": "foreground", "night_commerce": "foreground",
    "valley_at_blue_hour": "foreground",
}  # fmt: skip
SHOTS = (
    (90, 113, "riverside_traveler", "medium", "person", "cool", "people"),
    (113, 135, "meadow_above_valley", "wide", "scenery", "cool", "establishing"),
    (140, 157, "market_at_night", "wide", "people", "warm", "action"),
    (157, 184, "fog_in_pines", "wide", "scenery", "muted", "establishing"),
    (184, 209, "ornate_sanctuary", "wide", "scenery", "saturated", "establishing"),
    (209, 257, "front_of_temple", "wide", "person", "warm", "establishing"),
    (278, 293, "distant_walker_in_snow", "wide", "person", "cool", "action"),
    (293, 362, "snow_walking_closer", "medium", "person", "cool", "closer"),
)
PANELS = (
    (232, "skyline_inset_left", 0, "warm"),
    (244, "whitewater_inset_right", 2, "cool"),
    (257, "trail_inset_center", 1, "bright"),
)


def inset_geometry(
    box: tuple[float, float, float, float] = INSET,
) -> dict[str, Any]:
    x, y, w, h = box
    return {"fit": "cover", "keyframes": [{"tMs": 0, "x": x, "y": y, "w": w, "h": h}]}


def matte(
    anchor: str,
    start: int,
    end: int,
    white: bool,
    depth: int = 8,
) -> dict[str, Any]:
    layer = video(f"subject_{start}", start, end, "medium", "person", "cool", "people", INSET)
    layer.update(zIndex=depth, cutout={"subject": "person", "continues": anchor})
    if white:
        layer["tracks"] = {"brightness": [{"tMs": 0, "v": 0}], "invert": [{"tMs": 0, "v": 1}]}
    return layer


def template() -> dict[str, Any]:
    layers = [
        video(
            name, start, end, shot, subject, mood, "opener" if start == 0 else "transition", INSET
        )
        for (start, name, shot, subject, mood), end in zip(
            OPENING, [row[0] for row in OPENING[1:]] + [90], strict=True
        )
    ]
    layers.extend(leads(OPENING, LEADS, INSET))
    for start, end, name, shot, subject, mood, role in SHOTS:
        layer = video(name, start, end, shot, subject, mood, role, INSET)
        if name == "riverside_traveler":
            layer["tracks"] = {
                "grayscale": [
                    {"tMs": 0, "v": 0, "ease": "hold"},
                    {"tMs": ms(99) - ms(start), "v": 0.9},
                ],
                "motionSmear": [
                    {"tMs": ms(110) - ms(start), "v": 0},
                    {"tMs": ms(113) - ms(start), "v": 83},
                ],
            }
        if name == "snow_walking_closer":
            layer["tracks"] = {
                "opacity": [
                    {"tMs": 0, "v": 1},
                    {"tMs": ms(337) - ms(start), "v": 1},
                    {"tMs": ms(358) - ms(start), "v": 0},
                ],
                "blur": [{"tMs": 0, "v": 10}, {"tMs": ms(299) - ms(start), "v": 0}],
            }
        if name in ("meadow_above_valley", "market_at_night", "fog_in_pines", "ornate_sanctuary"):
            width = ms(end) - ms(start)
            layer["tracks"] = {
                "motionSmear": [
                    {"tMs": 0, "v": 76},
                    {"tMs": 170, "v": 0},
                    {"tMs": width - 125, "v": 0},
                    {"tMs": width, "v": 81},
                ]
            }
        layers.append(layer)
    for start, name, col, mood in PANELS:
        layers.append(
            video(
                name,
                start,
                278,
                "wide",
                "scenery",
                mood,
                "transition",
                (col / 3, Y, 1 / 3, HEIGHT),
            )
        )
        layers[-1]["zIndex"] = 1
    for start, end, col in (
        (230, 232, 0),
        (242, 244, 2),
        (254, 256, 1),  # bright on the reference 254-255 (box mean luma > 190)
        (278, 282, -1),  # ... and 278-281
    ):
        box = INSET if col < 0 else (col / 3, Y, 1 / 3, HEIGHT)
        layers.append({
            "id": f"flash_{start}", "type": "shape", "startMs": ms(start), "endMs": ms(end),
            "zIndex": 7, "fill": {"kind": "solid", "color": "#F7F8EB"},
            "geometry": inset_geometry(box),
            "tracks": {"opacity": [{"tMs": 0, "v": 0.92}, {"tMs": ms(end) - ms(start), "v": 0.4}]},
        })  # fmt: skip
    layers.extend([
        # the traveler's white shape shows twice: two frames over the valley, gone for two,
        # then over their own shot
        matte("riverside_traveler", 86, 88, True),
        matte("riverside_traveler", 90, 94, True),
        matte("riverside_traveler", 99, 113, False),
        matte("front_of_temple", 202, 209, True),
        matte("distant_walker_in_snow", 266, 268, True),
        matte("distant_walker_in_snow", 268, 278, False),
        title("eyes", 99, 113, "EYES", "#E61E16", 0.165, "Arial Black", 900, y=0.48),
        {
            "id": "night_orb", "type": "shape", "zIndex": 4,
            "startMs": ms(134), "endMs": ms(141),
            "fill": {"kind": "solid", "color": "#FFF6BF"},
            "geometry": inset_geometry((0.44, 0.464, 0.12, 0.072)),
            "clip": {"shape": "ellipse"},
            "tracks": {
                "clipProgress": [{"tMs": 0, "v": 0.36}],
                "blur": [{"tMs": 0, "v": 7}],
                "opacity": [{"tMs": 0, "v": 0.1}, {"tMs": 65, "v": 1}, {"tMs": 230, "v": 0}],
            },
        },
    ])  # fmt: skip
    return {
        "schemaVersion": "1.1", "id": "travel_v18", "kind": "template",
        "meta": {"title": "Winter-trail postcards", "durationMs": ms(END), "fps": 30,
                 "width": 1080, "height": 1920, "styleFamily": "inset-subject-reveal"},
        "background": {"type": "solid", "color": "#000000"},
        "provenance": {"createdBy": "hand"},
        "assets": [], "layers": layers,
        "warnings": [
            {"code": "UNSUPPORTED_EFFECT", "layerId": "night_orb",
             "message": "Orb and directional smear approximate the custom transition graphics."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "river_and_village_lead",
             "message": "Each opening shot's lead is smeared by eye on its first frame."},
            {"code": "FONT_APPROXIMATED", "layerId": "eyes",
             "message": "The source's red text is represented with an editable typeface."},
        ],
        "music": {"assetId": None, "beatsMs": []},
    }  # fmt: skip


if __name__ == "__main__":
    doc = template()
    apply_text_fits(doc, "travel_v18")
    apply_subject_boxes(doc, "travel_v18")
    apply_same_clip(doc, "travel_v18")
    validate_project(doc)
    output = Path(__file__).parents[1] / "travel_v18.json"
    output.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
