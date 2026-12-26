"""V23 woodland trip, measured repeating motifs and overlapped dissolves."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from same_clip import apply as apply_same_clip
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


# The shout that leaves the traveler's mouth and follows the pointing arm: per reference frame,
# the middle of its ink (x, y as frame fractions), its tilt in degrees and its size against the
# settled size, measured on the lettering's own yellow pixels.
SHOUT = (
    (72, 0.3749, 0.4242, 0.0, 0.72),
    (73, 0.3401, 0.4158, 6.6, 0.90),
    (74, 0.2857, 0.4123, 8.6, 1.085),
    (75, 0.2794, 0.4067, 9.6, 1.053),
    (76, 0.2833, 0.4043, 10.1, 1.014),
    (77, 0.2828, 0.4004, 11.1, 1.0),
    (78, 0.2769, 0.3944, 12.7, 1.0),
    (79, 0.2682, 0.3861, 14.8, 1.0),
    (80, 0.2679, 0.3860, 14.8, 1.0),
)
SHOUT_SIZE, SHOUT_SPACING, SHOUT_TALL, GLOW_BLUR = 0.052, -0.04, 1.75, 6.0
# SHOUT_TALL: the reference's letters are Orbitron's shapes but 1.75 times as tall for their
# width. Measured as the reference was, the slanted letters come out SHOUT_INK_X right of where
# the text is placed (and as tilted as it is turned: SHOUT_TILT 0).
SHOUT_INK_X, SHOUT_TILT = -0.006, 0.0


def shout() -> list[dict[str, Any]]:
    """Two text layers: the lettering, and under it an orange blurred copy as its glow. They
    start one frame early with nothing typed, so half is out on frame 72 and all on 73."""
    start, x0, y0 = 71, SHOUT[-1][1] + SHOUT_INK_X, SHOUT[-1][2]

    def track(column: int, base: float = 0.0) -> list[dict[str, Any]]:
        return [{"tMs": ms(row[0]) - ms(start), "v": round(row[column] - base, 4)} for row in SHOUT]

    def layer(name: str, color: str, z: int, blur: float) -> dict[str, Any]:
        tracks = {
            "x": track(1, x0 - SHOUT_INK_X), "y": track(2, y0),
            "rotate": track(3, -SHOUT_TILT), "scale": track(4),
            "anchorX": [{"tMs": 0, "v": x0}], "anchorY": [{"tMs": 0, "v": y0}],
        }  # fmt: skip
        if blur:
            tracks["blur"] = [{"tMs": 0, "v": blur}]
        return {
            "id": name, "type": "text", "text": "YEEAAHHHH!!!!", "editable": True, "zIndex": z,
            "startMs": ms(start), "endMs": ms(81), "position": {"x": x0, "y": y0},
            "style": {"fontFamily": "Orbitron", "sizeRel": SHOUT_SIZE, "weight": 900,
                      "italic": True, "color": color, "align": "center",
                      "letterSpacing": SHOUT_SPACING, "scaleY": SHOUT_TALL},
            "animation": {"in": "typewriter", "out": "none", "durationMs": ms(2)},
            "tracks": tracks,
        }  # fmt: skip

    top = len(SHOTS) + len(PANELS) + 10
    return [layer("shout_glow", "#F0781E", top, GLOW_BLUR), layer("shout", "#F3AD29", top + 1, 0)]


# The lettering that stands along the roadside in perspective: where the four corners of its
# block (top-left, top-right, bottom-right, bottom-left; frame fractions) are on each reference
# frame. Found by drawing the reference's own letters, upright and flat, through a corner pin
# and moving the corners until they covered its ink; frames 60-61, where it is still wiping
# in, continue the path of 62-65.
ROAD_PIN = (
    (60, (0.7676, 0.5581), (0.9805, 0.5645), (0.9360, 0.8148), (0.7446, 0.6892)),
    (61, (0.7687, 0.5586), (0.9817, 0.5654), (0.9364, 0.8196), (0.7462, 0.6905)),
    (62, (0.7697, 0.5594), (0.9832, 0.5658), (0.9369, 0.8240), (0.7478, 0.6921)),
    (63, (0.7709, 0.5592), (0.9841, 0.5679), (0.9372, 0.8299), (0.7494, 0.6930)),
    (64, (0.7719, 0.5599), (0.9855, 0.5686), (0.9376, 0.8348), (0.7512, 0.6943)),
    (65, (0.7729, 0.5608), (0.9870, 0.5686), (0.9381, 0.8387), (0.7526, 0.6961)),
    (66, (0.7736, 0.5612), (0.9876, 0.5686), (0.9384, 0.8420), (0.7535, 0.6973)),
    (67, (0.7736, 0.5614), (0.9865, 0.5688), (0.9375, 0.8448), (0.7538, 0.6979)),
    (68, (0.7726, 0.5612), (0.9831, 0.5688), (0.9341, 0.8467), (0.7532, 0.6988)),
    (69, (0.7705, 0.5603), (0.9757, 0.5676), (0.9272, 0.8477), (0.7512, 0.6996)),
    (70, (0.7675, 0.5594), (0.9638, 0.5654), (0.9173, 0.8488), (0.7484, 0.6994)),
)
# The reference spells the creator's name there; the template carries a neutral word of as
# many letters. ROAD_INK: the box of that word's ink when it is drawn unpinned (x, y, w, h),
# measured on a render: the rectangle the pin places.
ROAD_TEXT, ROAD_SIZE = "TRAVEL", 0.4
ROAD_INK = (0.0828, 0.3398, 0.8344, 0.2759)
ROAD_WIPE = ((60, 0.115), (61, 0.185), (62, 1.0))  # share of the frame shown, from the right


def road_lettering() -> dict[str, Any]:
    start = ROAD_PIN[0][0]
    x, y, w, h = ROAD_INK
    return {
        "id": "road_lettering", "type": "text", "text": ROAD_TEXT, "editable": True,
        "zIndex": len(SHOTS) + len(PANELS) + 10, "startMs": ms(start), "endMs": ms(71),
        "position": {"x": 0.5, "y": 0.5},
        "style": {"fontFamily": "Oxanium", "sizeRel": ROAD_SIZE, "weight": 800,
                  "color": "#65C2A0", "align": "center"},
        "animation": {"in": "none", "out": "none"},
        "pin": {"rect": {"x": x, "y": y, "w": w, "h": h}, "keyframes": [
            {"tMs": ms(row[0]) - ms(start), "corners": [list(c) for c in row[1:]]}
            for row in ROAD_PIN
        ]},
        "clip": {"shape": "rect", "dir": "right"},
        "tracks": {"clipProgress": [{"tMs": ms(n) - ms(start), "v": v} for n, v in ROAD_WIPE]},
    }  # fmt: skip


# The opening shot's subject comes back in front of the three panels, where and as large as
# the opening shot's first frame has it (a patch of that frame laid over reference frame 754
# agrees best unmoved and unscaled, 0.987), held still. It is a cut-out of a hidden shot
# linked to the opening shot's clip. The reference builds it up part by part over frames
# 737-744 (roof and windows, body, the people at its sides, wheels); here it builds up in
# tiles in about that order: (frame, tiles of a 6 x 4 grid over the picture, row by row,
# that show from it).
RETURN_START, RETURN_GRID = 737, (6, 4)
RETURN_TILES = (
    (737, (8, 9, 10)), (738, (13, 14, 16)), (739, (15, 7, 1, 2)), (740, (6, 12, 19)),
    (741, (20, 22, 0)), (742, (11, 17, 21)), (743, (23, 18, 3)), (744, (4, 5)),
)  # fmt: skip
RETURN_SUBJECT = {"x": 0.21, "y": 0.27, "w": 0.62, "h": 0.58}  # the car, by eye on a 5% grid


def opener_return() -> list[dict[str, Any]]:
    source = video("departure_return_source", RETURN_START, 755, "wide", "vehicle", "warm",
                   "closer")  # fmt: skip
    source["tracks"] = {"opacity": [{"tMs": 0, "v": 0}]}
    front = video("departure_return", RETURN_START, 755, "wide", "vehicle", "warm", "closer")
    cols, rows = RETURN_GRID
    order = [tile for _, tiles in RETURN_TILES for tile in tiles]
    shown, progress = 0, []
    for frame, tiles in RETURN_TILES:
        shown += len(tiles)
        progress.append({
            "tMs": ms(frame) - ms(RETURN_START),
            "v": 1 if shown == len(order) else round((shown - 0.5) / len(order), 4),
            "ease": "hold",
        })  # fmt: skip
    front.update(
        zIndex=len(SHOTS) + len(PANELS),
        cutout={"subject": "object", "continues": source["slot"]["slotId"],
                "subjectBox": dict(RETURN_SUBJECT)},
        timeMap=[{"tMs": 0, "v": 0}, {"tMs": ms(755) - ms(RETURN_START), "v": 0}],
        clip={"shape": "tiles", "cols": cols, "rows": rows, "order": order},
        tracks={"clipProgress": progress},
    )  # fmt: skip
    return [source, front]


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
    # The walker of the next shot shows two frames early, as a white shape over the car.
    lead = video("woods_lead", 15, 17, "medium", "person", "neutral", "transition")
    lead.update(
        zIndex=len(SHOTS),
        cutout={
            "subject": "person",
            "continues": "first_woods",
            "subjectBox": {"x": 0.46, "y": 0.4, "w": 0.14, "h": 0.6},
        },
        tracks={"brightness": [{"tMs": 0, "v": 0}], "invert": [{"tMs": 0, "v": 1}]},
    )
    layers.append(lead)
    layers.extend(panels())
    layers.extend(opener_return())
    layers.extend(bars())
    layers.extend(shout())
    layers.append(road_lettering())
    return {
        "schemaVersion": "1.1", "id": "travel_v23", "kind": "template",
        "meta": {"title": "Woodland journey", "durationMs": ms(755), "fps": 30,
                 "width": 1920, "height": 1080, "styleFamily": "woodland-journey"},
        "background": {"type": "solid", "color": "#000000"},
        "provenance": {"createdBy": "hand"},
        "assets": [], "layers": layers,
        "warnings": [
            {"code": "UNSUPPORTED_EFFECT", "layerId": "departure_return",
             "message": "The opening shot's subject returns in front of the three closing "
                        "panels building up in tiles; the reference builds it from its own "
                        "parts (roof, body, wheels, the people beside it), each fading in."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "last_steps",
             "message": "The tree trunk that slides in over the left closing panel is left "
                        "out."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "road_lettering",
             "message": "The roadside lettering wipes in with a hard edge; the reference's "
                        "wipe has a soft, see-through edge for its first two frames."},
            {"code": "FONT_APPROXIMATED", "layerId": "road_lettering",
             "message": "Oxanium ExtraBold stands in for the reference's square display face."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "shout",
             "message": "The shout is drawn on a straight line with every letter one size and "
                        "in front of the traveler. The reference bends it along an arc, pops "
                        "its letters in one by one and starts it behind the traveler's head."},
            {"code": "FONT_APPROXIMATED", "layerId": "shout",
             "message": "Orbitron Black, stretched tall, stands in for the reference's square "
                        "display face; its glow is a blurred copy underneath."},
        ],
        "music": {"assetId": None, "beatsMs": [], "sections": [
            {"name": "Arrival", "startMs": 0}, {"name": "Woodland and lake", "startMs": ms(126)},
            {"name": "Activity", "startMs": ms(367)}, {"name": "Departure", "startMs": ms(675)},
        ]},
    }  # fmt: skip


if __name__ == "__main__":
    doc = template()
    apply_same_clip(doc, "travel_v23")
    validate_project(doc)
    output = Path(__file__).parents[1] / "travel_v23.json"
    output.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
