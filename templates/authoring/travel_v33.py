"""V33 4:3 route film with exposure flashes, night-light overlaps and an open-sky close."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from subject_boxes import apply as apply_subject_boxes
from travel_v6 import title
from travel_v10 import ms, video

from copycut_schema import validate_project

END = 386
SHOTS = (
    (0, 10, "boat_on_water_opener", "wide", "vehicle", "cool", "opener"),
    (10, 28, "road_under_tree_canopy", "wide", "scenery", "saturated", "establishing"),
    (28, 51, "person_photographing_valley", "medium", "person", "cool", "people"),
    (49, 82, "friends_at_the_shore", "wide", "people", "warm", "action"),
    (78, 106, "birds_on_the_coast", "wide", "animal", "cool", "detail"),
    (102, 115, "traffic_lights_in_motion", "wide", "scenery", "dark", "transition"),
    (112, 138, "bus_seen_from_scooter", "wide", "vehicle", "neutral", "action"),
    (134, 170, "sunset_stall", "wide", "scenery", "warm", "establishing"),
    (168, 205, "shoes_on_the_shore", "detail", "person", "cool", "detail"),
    (205, 241, "motorcycle_on_winding_road", "wide", "person", "cool", "action"),
    (234, 279, "watcher_facing_sunset_sea", "medium", "person", "warm", "people"),
    (272, 321, "person_on_green_overlook", "wide", "person", "cool", "establishing"),
    (317, 322, "blue_reflection_pass", "wide", "scenery", "dark", "transition"),
    (322, 356, "motorcycles_in_forest", "wide", "vehicle", "saturated", "action"),
    (356, END, "sunset_portrait_closer", "medium", "person", "warm", "closer"),
)
CROSSFADES = {
    "friends_at_the_shore": 3,
    "birds_on_the_coast": 4,
    "traffic_lights_in_motion": 4,
    "bus_seen_from_scooter": 3,
    "shoes_on_the_shore": 2,
    "watcher_facing_sunset_sea": 7,
    "person_on_green_overlook": 7,
    "blue_reflection_pass": 3,
}
NEGATIVES = {
    "boat_on_water_opener": (8,),
    "road_under_tree_canopy": (11, 13),
    "shoes_on_the_shore": (203,),
    "motorcycle_on_winding_road": (205, 215, 217),
    "motorcycles_in_forest": (342,),
}
SMEAR = {
    "person_photographing_valley": ((28, 0), (44, 0), (48, 96), (51, 92)),
    "friends_at_the_shore": ((49, 106), (53, 12), (57, 0)),
    "traffic_lights_in_motion": ((102, 100), (114, 85)),
    "sunset_stall": ((134, 0), (158, 0), (166, 114)),
    "shoes_on_the_shore": ((168, 110), (175, 0)),
    "motorcycle_on_winding_road": ((205, 24), (209, 0), (228, 0), (234, 104), (241, 96)),
    "watcher_facing_sunset_sea": ((234, 104), (241, 0)),
    "person_on_green_overlook": ((272, 0), (310, 0), (317, 68)),
    "blue_reflection_pass": ((317, 90), (322, 118)),
}


def track(start: int, *points: tuple[int, float]) -> list[dict[str, Any]]:
    return [{"tMs": ms(frame) - ms(start), "v": value} for frame, value in points]


def light_leak(
    start: int,
    peak: int,
    end: int,
    color: str,
    y: float,
    streak: float,
) -> list[dict[str, Any]]:
    glow = {
        "id": f"glow_{start}", "type": "shape", "startMs": ms(start), "endMs": ms(end),
        "zIndex": 19, "blend": "screen",
        "fill": {"kind": "gradient", "colors": ["#000000", color, "#000000"], "angle": 22},
        "tracks": {"opacity": track(start, (start, 0.13), (peak, 0.7), (end, 0))},
    }  # fmt: skip
    line = {
        "id": f"light_streak_{start}", "type": "shape",
        "startMs": ms(start), "endMs": ms(end), "zIndex": 20, "blend": "screen",
        "fill": {"kind": "solid", "color": "#EEFDFF"},
        "geometry": {"fit": "cover", "keyframes": [
            {"tMs": 0, "x": 0.24, "y": y, "w": 0.21, "h": 0.018}
        ]},
        "tracks": {
            "opacity": track(start, (start, 0.1), (peak, 0.95), (end, 0)),
            "x": track(start, (start, -streak), (end, streak)),
            "rotate": [{"tMs": 0, "v": -9}],
            "blur": [{"tMs": 0, "v": 2.5}],
        },
    }  # fmt: skip
    return [glow, line]


def template() -> dict[str, Any]:
    layers = []
    for depth, (start, end, name, size, subject, mood, role) in enumerate(SHOTS):
        layer = video(name, start, end, size, subject, mood, role)
        layer["zIndex"] = depth
        tracks: dict[str, Any] = {}
        if name in CROSSFADES:
            frames = CROSSFADES[name]
            tracks["opacity"] = track(start, (start, 0.18), (start + frames, 1))
        if name in NEGATIVES:
            frames = NEGATIVES[name]
            values = [] if frames[0] == start else [(start, 0)]
            for frame in frames:
                values.extend([(frame, 1), (frame + 1, 0)])
            tracks["invert"] = [dict(key, ease="hold") for key in track(start, *values)]
        if name in SMEAR:
            tracks["motionSmear"] = track(start, *SMEAR[name])
            tracks["smearAngle"] = [{"tMs": 0, "v": 0}]
        if name == "sunset_stall":
            layer["clip"] = {"shape": "rect", "dir": "up"}
            tracks["clipProgress"] = track(start, (134, 0.32), (136, 0.49), (138, 1))
        if tracks:
            layer["tracks"] = tracks
        layers.append(layer)
    for start, end, anchor in (
        (27, 28, "person_photographing_valley"),
        (353, 356, "sunset_portrait_closer"),
    ):
        matte = video(f"subject_{start}", start, end, "medium", "person", "bright", "transition")
        matte.update(zIndex=25, cutout={"subject": "person", "continues": anchor})
        matte["tracks"] = {"brightness": [{"tMs": 0, "v": 0}], "invert": [{"tMs": 0, "v": 1}]}
        if start == 353:
            matte["tracks"]["opacity"] = [
                {"tMs": ms(f) - ms(start), "v": v, "ease": "hold"}
                for f, v in ((353, 1), (354, 0), (355, 1))
            ]
        layers.append(matte)
    for cue in (
        (0, 1, 4, "#4566F8", 0.18, 0.18),
        (102, 108, 114, "#1589BC", 0.75, 0.46),
        (164, 168, 175, "#26A9CC", 0.23, 0.43),
        (228, 232, 237, "#33BEFF", 0.64, 0.42),
        (313, 318, 322, "#2C35CC", 0.29, 0.48),
    ):
        layers.extend(light_leak(*cue))
    for start, end, fill in ((174, 203, "#FAF9EC"), (203, 204, "#18110F"), (204, 205, "#FAF9EC")):
        credit = title(
            f"credit_{start}",
            start,
            end,
            "the.pruthviii",
            fill,
            0.124,
            "Arial",
            900,
            x=0.251,
            y=0.733,
        )
        credit["zIndex"] = 22
        credit["style"]["italic"] = True
        layers.append(credit)
    return {
        "schemaVersion": "1.1", "id": "travel_v33", "kind": "template",
        "meta": {"title": "Roads and shorelines", "durationMs": ms(END), "fps": 30,
                 "width": 1440, "height": 1080, "styleFamily": "coastal-ride-light-trails"},
        "background": {"type": "solid", "color": "#000000"},
        "provenance": {"createdBy": "hand"},
        "assets": [], "layers": layers,
        "warnings": [
            {"code": "FONT_APPROXIMATED", "layerId": "credit_174",
             "message": "Position and timing are measured. Editable text approximates the logo."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "glow_102",
             "message": "Animated streaks approximate layered light and reflection footage."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "sunset_stall",
             "message": "A bottom-up reveal approximates the shop's custom foreground matte."},
        ],
        "music": {"assetId": None, "beatsMs": []},
    }  # fmt: skip


if __name__ == "__main__":
    doc = template()
    apply_subject_boxes(doc, "travel_v33")
    validate_project(doc)
    output = Path(__file__).parents[1] / "travel_v33.json"
    output.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
