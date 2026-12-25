"""V23 woodland trip, measured repeating motifs and overlapped dissolves."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from travel_v10 import ms, video

from copycut_schema import validate_project

SHOTS = (
    (0, "departure", "wide", "vehicle", "warm", "opener"),
    (17, "first_woods", "medium", "person", "muted", "people"),
    (37, "food_stop", "detail", "food", "warm", "detail"),
    (47, "driver", "medium", "person", "muted", "transition"),
    (58, "road_departure", "wide", "vehicle", "cool", "transition"),
    (71, "open_car", "medium", "person", "bright", "people"),
    (81, "tunnel_of_trees", "wide", "scenery", "cool", "establishing"),
    (89, "arrival_sign", "detail", "object", "cool", "detail"),
    (98, "first_pool", "wide", "people", "cool", "action"),
    (126, "first_lake", "wide", "scenery", "cool", "establishing"),
    (150, "first_group", "medium", "people", "warm", "people"),
    (179, "group_woods", "wide", "people", "warm", "action"),
    (208, "lakeside_walk", "wide", "people", "cool", "people"),
    (236, "path_detail", "detail", "people", "warm", "detail"),
    (265, "hill_rest", "wide", "people", "cool", "establishing"),
    (284, "lake_rest", "wide", "scenery", "cool", "establishing"),
    (336, "forest_shadows", "wide", "scenery", "dark", "establishing"),
    (367, "pool_action", "wide", "person", "cool", "action"),
    (372, "pool_overhead", "wide", "people", "cool", "action"),
    (405, "arms_out", "medium", "person", "muted", "action"),
    (415, "mono_group", "wide", "people", "muted", "people"),
    (427, "mono_tree", "wide", "scenery", "muted", "establishing"),
    (436, "mono_walk", "wide", "people", "muted", "people"),
    (445, "quiet_water", "wide", "person", "dark", "establishing"),
    (472, "lake_reveal", "wide", "person", "cool", "establishing"),
    (507, "friends_on_road", "medium", "people", "bright", "action"),
    (534, "window_view", "medium", "person", "muted", "transition"),
    (559, "group_return", "wide", "people", "warm", "people"),
    (586, "sunny_woods", "wide", "scenery", "warm", "establishing"),
    (612, "canopy", "wide", "person", "warm", "establishing"),
    (635, "forest_friends", "wide", "people", "muted", "people"),
    (675, "lake_bookend", "wide", "scenery", "warm", "closer"),
)
DISSOLVES = {179: 6, 534: 6, 559: 7}

# The closing composite: three leaning panels fade in left to right over the lake, which stays
# behind them to the end. (first frame, frames to fade in, name, labels, x of the top-left,
# top-right, bottom-right and bottom-left corner), read off reference frame 728.
PANEL_TOP, PANEL_BOTTOM = 0.070, 0.937
PANELS = (
    (695, 4, "last_steps", "wide", "people", "warm", (0.074, 0.408, 0.328, 0.074)),
    (702, 3, "lake_pause", "medium", "person", "cool", (0.437, 0.691, 0.586, 0.364)),
    (708, 6, "shore_walk", "wide", "person", "cool", (0.726, 0.937, 0.937, 0.625)),
)


# Black bars close in from the top and bottom three times: (frame, bar height as a share of the
# frame), read off the reference's dark rows. The last episode's bottom bar sits on dark footage,
# so the top bar's heights are used for both.
BAR = 0.15
BAR_EPISODES = (
    ((367, 0.006), (381, 0.017), (392, 0.033), (400, 0.056), (405, 0.078), (408, 0.1),
     (410, 0.122), (411, 0.144), (444, 0.144), (445, 0.122), (447, 0.1), (450, 0.078),
     (454, 0.056), (458, 0.033), (464, 0.017), (471, 0)),
    ((534, 0.006), (542, 0.017), (549, 0.033), (554, 0.056), (558, 0.078), (563, 0.1),
     (566, 0.106), (575, 0.1), (581, 0.078), (586, 0.056), (590, 0.033), (594, 0.017), (602, 0)),
    ((664, 0.006), (668, 0.017), (671, 0.033), (674, 0.061), (676, 0.094), (677, 0.139),
     (678, 0.111), (680, 0.086), (683, 0.066), (686, 0.044), (691, 0.028), (698, 0.011),
     (706, 0)),
)  # fmt: skip


def bars() -> list[dict[str, Any]]:
    out = []
    for n, points in enumerate(BAR_EPISODES):
        start, end = points[0][0], points[-1][0]
        for side, y, direction in (("top", 0.0, "down"), ("bottom", 1 - BAR, "up")):
            out.append({
                "id": f"bar_{side}_{n + 1}", "type": "shape", "zIndex": 60,
                "startMs": ms(start), "endMs": ms(end),
                "fill": {"kind": "solid", "color": "#000000"},
                "geometry": {"keyframes": [{"tMs": 0, "x": 0, "y": y, "w": 1, "h": BAR}]},
                "clip": {"shape": "rect", "dir": direction},
                "tracks": {"clipProgress": [
                    {"tMs": ms(frame) - ms(start), "v": round(height / BAR, 4), "ease": "linear"}
                    for frame, height in points
                ]},
            })  # fmt: skip
    return out


def panels() -> list[dict[str, Any]]:
    out = []
    for n, (start, fade, name, scale, subject, mood, corners) in enumerate(PANELS):
        left, width = min(corners), max(corners) - min(corners)
        box = (left, PANEL_TOP, round(width, 4), PANEL_BOTTOM - PANEL_TOP)
        layer = video(name, start, 755, scale, subject, mood, "people", box)
        top_left, top_right, bottom_right, bottom_left = (
            round((x - left) / width, 4) for x in corners
        )
        layer.update(
            zIndex=len(SHOTS) + n,
            clip={"shape": "polygon", "points": [
                [top_left, 0], [top_right, 0], [bottom_right, 1], [bottom_left, 1]
            ]},
            tracks={
                "clipProgress": [{"tMs": 0, "v": 0.9999}],
                "opacity": [{"tMs": 0, "v": 0}, {"tMs": ms(start + fade) - ms(start), "v": 1}],
            },
        )  # fmt: skip
        out.append(layer)
    return out


def template() -> dict[str, Any]:
    layers = []
    starts = [row[0] for row in SHOTS] + [755]
    for i, (start, name, scale, subject, mood, role) in enumerate(SHOTS):
        cut = starts[i + 1]
        layer = video(name, start, cut + DISSOLVES.get(cut, 0), scale, subject, mood, role)
        layer["zIndex"] = i
        tracks = {}
        fade = DISSOLVES.get(start)
        if fade:
            tracks["opacity"] = [{"tMs": 0, "v": 0}, {"tMs": ms(start + fade) - ms(start), "v": 1}]
        if 415 <= start <= 436:
            tracks["grayscale"] = [{"tMs": 0, "v": 1}]
        if tracks:
            layer["tracks"] = tracks
        layers.append(layer)
    layers.extend(panels())
    layers.extend(bars())
    return {
        "schemaVersion": "1.1", "id": "travel_v23", "kind": "template",
        "meta": {"title": "Woodland journey", "durationMs": ms(755), "fps": 30,
                 "width": 1920, "height": 1080, "styleFamily": "woodland-journey"},
        "background": {"type": "solid", "color": "#000000"},
        "provenance": {"createdBy": "hand"},
        "assets": [], "layers": layers,
        "warnings": [
            {"code": "UNSUPPORTED_EFFECT", "layerId": "last_steps",
             "message": "The car from the opening that assembles in front of the three closing "
                        "panels, and the tree trunk that slides over the left one, are left "
                        "out."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "road_departure",
             "message": "The lettering laid in perspective on the road is left out."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "open_car",
             "message": "The tilted hand-lettered shout beside the traveler is left out."},
        ],
        "music": {"assetId": None, "beatsMs": [], "sections": [
            {"name": "Arrival", "startMs": 0}, {"name": "Woodland and lake", "startMs": ms(126)},
            {"name": "Activity", "startMs": ms(367)}, {"name": "Departure", "startMs": ms(675)},
        ]},
    }  # fmt: skip


if __name__ == "__main__":
    doc = template()
    validate_project(doc)
    output = Path(__file__).parents[1] / "travel_v23.json"
    output.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
