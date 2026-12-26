"""V12 clockwise-turned action montage with measured match transitions."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from same_clip import apply as apply_same_clip
from travel_v10 import ms, video

from copycut_schema import validate_project

END = 528
# Each outgoing shot includes the interval still visible during the incoming reveal.
SHOTS = (
    (0, 37, "hillside_departure", "wide", "person", "warm", "opener"),
    (30, 63, "lookout_traveler", "wide", "person", "cool", "establishing"),
    (51, 118, "valley_roadside_stop", "wide", "vehicle", "muted", "establishing"),
    (118, 152, "steering_wheel", "detail", "object", "warm", "action"),
    (144, 177, "offroad_jeep", "medium", "vehicle", "muted", "action"),
    (177, 218, "hikers_ridge", "wide", "people", "cool", "action"),
    (218, 232, "riders_in_rain", "medium", "person", "warm", "people"),
    # one clip, jumping on at 239
    (228, 239, "rain_road_wide", "wide", "vehicle", "muted", "action"),
    (239, 248, "rain_road_wide_2", "wide", "vehicle", "muted", "action"),
    (242, 279, "rain_road_close", "medium", "vehicle", "warm", "action"),
    (279, 296, "friends_on_peak", "medium", "people", "bright", "people"),
    (292, 317, "forest_motorcycle_ride", "wide", "vehicle", "warm", "action"),
    (317, 370, "ride_through_village", "wide", "vehicle", "muted", "action"),
    (370, 406, "riders_in_cloud", "medium", "people", "muted", "people"),
    (392, 439, "motorcycle_at_meadow", "medium", "vehicle", "muted", "action"),
    (439, END, "friends_running_closer", "wide", "people", "cool", "closer"),
)
# Directions refer to the exported portrait frame after the clockwise quarter turn.
DIAGONALS = {
    "lookout_traveler": (37, "bottomLeft"),
    "valley_roadside_stop": (63, "topLeft"),
    "rain_road_wide": (232, "topRight"),
    "rain_road_close": (248, "topRight"),
    "forest_motorcycle_ride": (296, "topRight"),
    "motorcycle_at_meadow": (406, "bottomLeft"),
}


def timed_track(start: int, *points: tuple[int, float]) -> list[dict[str, Any]]:
    return [{"tMs": ms(frame) - ms(start), "v": value} for frame, value in points]


def template() -> dict[str, Any]:
    layers = []
    for depth, (start, end, name, size, subject, mood, role) in enumerate(SHOTS):
        layer = video(name, start, end, size, subject, mood, role)
        layer["zIndex"] = depth
        layer["geometry"]["sourceTurn"] = 90
        if name in DIAGONALS:
            fully_open, corner = DIAGONALS[name]
            layer["clip"] = {"shape": "rect", "dir": corner}
            layer["tracks"] = {"clipProgress": timed_track(start, (start, 0.08), (fully_open, 1))}
        layers.append(layer)
    named = {layer["id"]: layer for layer in layers}
    wheel, jeep, closer = (
        named[name] for name in ("steering_wheel", "offroad_jeep", "friends_running_closer")
    )
    wheel["tracks"] = {
        "scale": timed_track(118, (132, 1), (144, 1.7), (151, 2)),
        "radialSmear": timed_track(118, (136, 0), (148, 0.75)),
    }
    wheel["slot"]["signature"]["notes"] = (
        "Driver perspective with a large, clearly visible steering-wheel hub centered in frame. "
        "The hub becomes the doorway into the following vehicle shot."
    )
    jeep["clip"] = {"shape": "ellipse", "cx": 0.48, "cy": 0.55}
    jeep["tracks"] = {
        "clipProgress": timed_track(144, (144, 0.12), (146, 0.32), (149, 0.82), (152, 1))
    }
    # A subject shown ahead of its shot (`_prelap`) or kept after it (`_front`). `slide` is how
    # far along the upright picture's width it sits from its place, frame by frame: the
    # portrait frame's height, since the picture is turned.
    for name, start, end, anchor, subject, slide in (
        ("lookout_traveler_front", 51, 63, "lookout_traveler", "person", ()),
        ("steering_wheel_prelap", 98, 118, "steering_wheel", "object",
         ((98, 0.58), (99, 0.5), (100, 0.36), (101, 0.25), (102, 0.16), (103, 0.11), (104, 0.09))),
        ("hikers_ridge_prelap", 164, 177, "hikers_ridge", "person", ()),
        ("riders_in_rain_prelap", 206, 218, "riders_in_rain", "person", ()),
        ("friends_on_peak_prelap", 266, 279, "friends_on_peak", "people", ()),
        ("ride_through_village_prelap", 306, 317, "ride_through_village", "person",
         ((306, 0.45), (308, 0.28), (310, 0.15), (312, 0.13))),
        ("riders_in_cloud_prelap", 361, 370, "riders_in_cloud", "person", ()),
        ("village_rider_front", 370, 374, "ride_through_village", "person",
         ((370, 0.1), (371, 0.15), (372, 0.22), (373, 0.29))),
    ):  # fmt: skip
        overlay = video(name, start, end, "medium", subject, "neutral", "transition")
        overlay["geometry"]["sourceTurn"] = 90
        if slide:
            overlay["geometry"]["keyframes"] = [
                {"tMs": ms(frame) - ms(start), "x": 0, "y": y, "w": 1, "h": 1} for frame, y in slide
            ]
        overlay.update(zIndex=20, cutout={"subject": subject, "continues": anchor})
        layers.append(overlay)
    closer["tracks"] = {
        "grayscale": timed_track(439, (439, 1), (453, 0), (475, 0), (480, 1), (496, 1), (501, 0)),
        "contrast": timed_track(
            439, (439, 1.25), (455, 1), (476, 1), (480, 1.24), (496, 1.24), (501, 1)
        ),
        "opacity": timed_track(439, (439, 1), (520, 1), (528, 0.52)),
    }
    for start, peak, end, hue in (
        (155, 160, 169, "#FFE4AE"),
        (427, 432, 441, "#EADAA8"),
        (503, 507, 513, "#F6EAC6"),
    ):
        layers.append({
            "id": f"light_{start}", "type": "shape", "zIndex": 25, "blend": "screen",
            "startMs": ms(start), "endMs": ms(end),
            "fill": {"kind": "gradient", "colors": ["#000000", hue, "#000000"], "angle": 155},
            "tracks": {"opacity": timed_track(start, (start, 0), (peak, 0.9), (end, 0))},
        })  # fmt: skip
    # These bars evoke the final vertical marks in the upright source view.
    for i, y in enumerate((0.08, 0.225, 0.39, 0.54, 0.72, 0.89)):
        layers.append({
            "id": f"closing_ink_{i}", "type": "shape", "zIndex": 25,
            "startMs": ms(523 + i % 3), "endMs": ms(END),
            "fill": {"kind": "solid", "color": "#EDE4CC"},
            "geometry": {"fit": "cover", "keyframes": [
                {"tMs": 0, "x": 0, "y": y, "w": 1, "h": 0.012 + i % 3 * 0.009}
            ]},
            "tracks": {"opacity": [{"tMs": 0, "v": 0.52}]},
        })  # fmt: skip
    return {
        "schemaVersion": "1.1", "id": "travel_v12", "kind": "template",
        "meta": {"title": "On the road with friends", "durationMs": ms(END), "fps": 30,
                 "width": 1080, "height": 1920, "styleFamily": "sideways-action-match-cuts"},
        "background": {"type": "solid", "color": "#000000"},
        "provenance": {"createdBy": "hand"},
        "assets": [], "layers": layers,
        "warnings": [
            {"code": "UNSUPPORTED_EFFECT", "layerId": "offroad_jeep",
             "message": "The wheel portal uses an ellipse and approximate lens warp."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "valley_roadside_stop",
             "message": "The people of the opener, the valley and the meadow shots slide into "
                        "their own shot a moment after it starts; they are there from its start."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "steering_wheel_prelap",
             "message": "The slide of the subjects shown ahead of their shots is set by eye."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "hikers_ridge_prelap",
             "message": "Subject lead-ins require clean mattes and do not include debris effects."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "closing_ink_0",
             "message": "Flash and closing ink blocks approximate the original painted elements."},
        ],
        "music": {"assetId": None, "beatsMs": []},
    }  # fmt: skip


if __name__ == "__main__":
    doc = template()
    apply_same_clip(doc, "travel_v12")
    validate_project(doc)
    output = Path(__file__).parents[1] / "travel_v12.json"
    output.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
