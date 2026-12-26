"""Hand-measured V8 route montage with continuous tile reveals at 25 fps."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from same_clip import apply as apply_same_clip
from subject_boxes import apply as apply_subject_boxes
from travel_v10 import video

from copycut_schema import validate_project

FPS = 25
END = 345

# Start times include the first visible piece of the incoming shot.
SHOTS = (
    (0, 15, "peak_opener", "wide", "person", "cool", "opener"),
    (8, 30, "passenger_window", "medium", "person", "dark", "people"),
    (20, 43, "route_marker", "detail", "object", "warm", "detail"),
    (33, 55, "jeep_stop", "wide", "people", "warm", "action"),
    (47, 84, "rocky_riverbank", "wide", "scenery", "cool", "establishing"),
    (67, 100, "walker_by_ridge", "wide", "person", "cool", "people"),
    (92, 113, "mountain_waterfall", "wide", "scenery", "warm", "establishing"),
    (113, 122, "roadside_friends", "medium", "people", "saturated", "people"),
    (122, 130, "snow_from_window", "wide", "scenery", "cool", "transition"),
    (130, 150, "road_in_valley", "wide", "scenery", "muted", "action"),
    (150, 162, "river_at_sunset", "wide", "scenery", "cool", "establishing"),
    (162, 169, "roadside_activity", "wide", "people", "warm", "action"),
    (169, 221, "night_mountain_ridge", "extreme_wide", "scenery", "dark", "establishing"),
    (180, 221, "sunlit_ridge", "extreme_wide", "scenery", "warm", "transition"),
    # The night ridge again, as a window in the middle of the daytime half.
    (196, 217, "night_ridge_window", "extreme_wide", "scenery", "dark", "transition"),
    (221, 238, "rearview_mirror", "detail", "object", "cool", "detail"),
    (238, 254, "hillside_village", "wide", "scenery", "muted", "establishing"),
    (254, 271, "walkers_by_water", "wide", "people", "cool", "people"),
    (271, 284, "roadside_truck", "wide", "vehicle", "warm", "transition"),
    (276, 289, "hilltown_portrait", "medium", "person", "cool", "people"),
    (289, 305, "mountain_at_sunset", "extreme_wide", "scenery", "warm", "establishing"),
    (305, 320, "stars_over_ridge", "extreme_wide", "scenery", "dark", "establishing"),
    (320, 340, "tree_framed_gate", "wide", "scenery", "warm", "establishing"),
    (320, END, "peak_closer", "wide", "person", "cool", "closer"),
)

# Cell order is row-major. The incoming shot continues playing under its clip.
TILE_REVEALS = {
    "passenger_window": (
        (0, 1, 2, 3, 4, 5, 6, 7, 8),
        ((8, 3), (9, 4), (10, 5), (12, 6), (13, 7), (15, 9)),
    ),
    "route_marker": (
        (6, 7, 8, 5, 4, 3, 0, 1, 2),
        ((20, 1), (21, 3), (24, 4), (25, 5), (27, 7), (28, 8), (30, 9)),
    ),
    "jeep_stop": (
        (2, 1, 0, 4, 3, 5, 7, 8, 6),
        ((33, 1), (34, 3), (36, 4), (38, 5), (39, 6), (40, 8), (43, 9)),
    ),
    "rocky_riverbank": (
        (6, 7, 8, 5, 4, 3, 0, 1, 2),
        ((47, 3), (48, 4), (49, 5), (51, 6), (53, 7), (55, 9)),
    ),
    "hilltown_portrait": ((1, 0, 3, 6, 2, 7, 5, 8, 4), ((276, 1), (278, 3), (279, 6), (284, 9))),
}

MOVING_WINDOWS = {
    "walker_by_ridge": (
        (67, 0.42, 0.66, 0.20, 0.22),
        (69, 0.51, 0.79, 0.20, 0.21),
        (72, 0.09, 0.72, 0.28, 0.28),
        (74, 0.06, 0.48, 0.33, 0.29),
        (77, 0.67, 0.72, 0.33, 0.28),
        (79, 0.18, 0.72, 0.33, 0.28),
        (82, 0, 0.42, 0.33, 0.29),
        (84, 0, 0, 1, 1),
    ),
    "mountain_waterfall": (
        (92, 0.33, 0.33, 0.33, 0.34),
        (96, 0.33, 0, 0.33, 0.67),
        (100, 0, 0, 1, 1),
    ),
    "peak_closer": (
        (320, 0.29, 0, 0.29, 0.28),
        (323, 0.45, 0.06, 0.28, 0.31),
        (326, 0.06, 0.51, 0.29, 0.31),
        (329, 0.09, 0, 0.29, 0.28),
        (332, 0.61, 0, 0.29, 0.29),
        (337, 0.55, 0.75, 0.42, 0.25),
        (340, 0, 0, 1, 1),
    ),
}


def ms(frame: int) -> int:
    return frame * 40


def region(
    name: str, start: int, end: int, shot: str, subject: str, mood: str, role: str
) -> dict[str, Any]:
    layer = video(name, start, end, shot, subject, mood, role)
    layer.update(startMs=ms(start), endMs=ms(end))
    layer["slot"]["signature"]["minContinuousMs"] = ms(end - start)
    return layer


def labels() -> list[dict[str, Any]]:
    return [
        {
            "id": name, "type": "text", "text": words, "editable": True, "zIndex": 40,
            "startMs": 0, "endMs": ms(END), "position": {"x": x, "y": 0.502},
            # Fitted to the reference: the narrow face before was 60% too wide at this height.
            "style": {"fontFamily": "League Gothic", "sizeRel": 0.057, "weight": 700,
                      "color": "#F6F3DD", "align": "center"},
        }
        for name, words, x in (
            ("elevation", "14,800 FEET", 0.155),
            ("coordinates", "32.9585° N, 77.2486° E", 0.7988),
        )
    ]  # fmt: skip


def template() -> dict[str, Any]:
    layers = []
    for depth, (start, end, name, shot, subject, mood, role) in enumerate(SHOTS):
        layer = region(name, start, end, shot, subject, mood, role)
        layer["zIndex"] = depth
        if name in TILE_REVEALS:
            order, cues = TILE_REVEALS[name]
            layer["clip"] = {"shape": "tiles", "cols": 3, "rows": 3, "order": list(order)}
            layer["tracks"] = {
                "clipProgress": [
                    {
                        "tMs": ms(frame - start),
                        "v": 1 if count == 9 else (count - 0.5) / 9,
                        "ease": "hold",
                    }
                    for frame, count in cues
                ]
            }
        if name in MOVING_WINDOWS:
            layer["mask"] = {
                "keyframes": [
                    {"tMs": ms(frame - start), "x": x, "y": y, "w": w, "h": h, "ease": "hold"}
                    for frame, x, y, w, h in MOVING_WINDOWS[name]
                ]
            }
        if name == "sunlit_ridge":
            # A daytime half-frame faces the night ridge, then steps through its center.
            layer["clip"] = {
                "shape": "tiles",
                "cols": 4,
                "rows": 4,
                "order": [0, 4, 8, 12, 1, 5, 9, 13, 6, 10, 2, 14, 3, 7, 11, 15],
            }
            layer["tracks"] = {
                "clipProgress": [
                    {"tMs": ms(at - start), "v": (n - 0.5) / 16, "ease": "hold"}
                    for at, n in ((180, 4), (182, 8), (200, 10))
                ]
            }
        if name == "night_ridge_window":
            layer["mask"] = {
                "keyframes": [{"tMs": 0, "x": 0.246, "y": 0.245, "w": 0.254, "h": 0.505}]
            }
        layers.append(layer)
    # One-frame returns of an earlier picture: the valley road under the river's white shape
    # and under the runner's, and another picture twice in the ridge's two windows.
    for name, start, end, brightness, window in (
        ("valley_return", 152, 155, ((152, 1), (153, 2)), None),
        ("valley_return_2", 161, 162, (), None),
        ("ridge_flick_1", 213, 214, (), (0.25, 0.25, 0.5, 0.5)),
        ("ridge_flick_2", 215, 216, (), (0.25, 0.25, 0.5, 0.5)),
    ):
        layer = region(name, start, end, "wide", "scenery", "muted", "transition")
        layer["zIndex"] = 30
        if brightness:
            layer["tracks"] = {
                "brightness": [
                    {"tMs": ms(frame - start), "v": value, "ease": "hold"}
                    for frame, value in brightness
                ]
            }
        if window:
            x, y, w, h = window
            layer["mask"] = {"keyframes": [{"tMs": 0, "x": x, "y": y, "w": w, "h": h}]}
        layers.append(layer)
    # A subject ahead of its shot as a white shape; the last one then shows as itself.
    for name, start, end, anchor, subject, white in (
        ("pair_silhouette", 18, 20, "walkers_by_water", "people", 2),
        ("jeep_stop_silhouette", 33, 35, "jeep_stop", "person", 2),
        ("ridge_walker_silhouette", 81, 84, "walker_by_ridge", "person", 3),
        ("roadside_silhouette", 110, 113, "roadside_friends", "person", 3),
        ("river_silhouette", 153, 155, "river_at_sunset", "foreground", 2),
        ("runner_silhouette", 160, 162, "roadside_activity", "person", 2),
        ("mirror_silhouette", 219, 221, "rearview_mirror", "object", 2),
        ("hilltown_silhouette", 274, 279, "hilltown_portrait", "person", 2),
    ):
        layer = region(name, start, end, "medium", "person", "bright", "transition")
        tracks = {"brightness": [{"tMs": 0, "v": 0}], "invert": [{"tMs": 0, "v": 1}]}
        if white < end - start:
            tracks = {
                "brightness": [
                    {"tMs": 0, "v": 0, "ease": "hold"}, {"tMs": ms(white), "v": 1}
                ],
                "invert": [{"tMs": 0, "v": 1, "ease": "hold"}, {"tMs": ms(white), "v": 0}],
            }  # fmt: skip
        layer.update(zIndex=45, cutout={"subject": subject, "continues": anchor}, tracks=tracks)
        layers.append(layer)
    layers.extend(labels())
    # The sunset peak cuts in under a warm light leak for two frames, over the labels too.
    # Colours: frame 289 and 290 against 291 as a screen blend, read on a 4 x 3 grid.
    for frame, angle, colors in (
        (289, 90, ["#F28026", "#A8300D"]),
        (290, 60, ["#FAF778", "#F28C33", "#C44714"]),
    ):
        layers.append({
            "id": f"sunset_leak_{frame}", "type": "shape", "zIndex": 46, "blend": "screen",
            "startMs": ms(frame), "endMs": ms(frame + 1),
            "fill": {"kind": "gradient", "colors": colors, "angle": angle},
        })  # fmt: skip
    return {
        "schemaVersion": "1.1", "id": "travel_v8", "kind": "template",
        "meta": {"title": "High mountain route", "durationMs": ms(END), "fps": FPS,
                 "width": 1920, "height": 1080, "styleFamily": "mountain-tile-reveal"},
        "background": {"type": "solid", "color": "#000000"},
        "provenance": {"createdBy": "hand"},
        "assets": [], "layers": layers,
        "warnings": [
            {"code": "FONT_APPROXIMATED", "layerId": "coordinates",
             "message": "The source route labels use an approximate condensed face."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "walker_by_ridge",
             "message": "The paired moving windows use one tracked window for each reveal."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "roadside_silhouette",
             "message": "Included silhouette beats need a clean subject matte in the new footage."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "pair_silhouette",
             "message": "The two white figures at the start belong to no shot of the Reel; "
                        "they are cut from the walkers' shot."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "mirror_silhouette",
             "message": "The mirror's own picture, in a window behind its white shape, "
                        "is not drawn."},
        ],
        "music": {"assetId": None, "beatsMs": []},
    }  # fmt: skip


if __name__ == "__main__":
    doc = template()
    apply_subject_boxes(doc, "travel_v8")
    apply_same_clip(doc, "travel_v8")
    validate_project(doc)
    output = Path(__file__).parents[1] / "travel_v8.json"
    output.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
