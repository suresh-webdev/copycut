"""V30 ultrawide rainy ride with staggered type, glitch cuts and a dark close."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from same_clip import apply as apply_same_clip
from travel_v6 import title
from travel_v10 import ms, video

from copycut_schema import validate_project

END = 426
SHOTS = (
    (0, 76, "scooter_on_green_lane", "wide", "vehicle", "cool", "opener"),
    (76, 101, "walker_into_mist", "wide", "person", "muted", "establishing"),
    (101, 107, "clouded_ridge_glimpse", "wide", "scenery", "muted", "transition"),
    (107, 113, "rain_swollen_stream", "wide", "scenery", "cool", "transition"),
    (112, 118, "traveler_by_river", "medium", "person", "cool", "people"),
    (118, 124, "feet_on_rain_path", "detail", "person", "saturated", "detail"),
    (124, 149, "cliffside_steps", "wide", "person", "cool", "action"),
    (149, 171, "road_traffic_from_scooter", "wide", "vehicle", "cool", "action"),
    (171, 196, "open_field_in_fog", "wide", "scenery", "muted", "establishing"),
    (196, 220, "passenger_ride_in_rain", "wide", "person", "cool", "action"),
    (220, 243, "roadside_bus", "wide", "vehicle", "saturated", "action"),
    (243, 266, "roadside_landmark", "wide", "object", "cool", "detail"),
    (266, 289, "green_mountain_profile", "extreme_wide", "scenery", "cool", "establishing"),
    (289, 314, "friends_at_green_overlook", "wide", "people", "cool", "people"),
    (306, 337, "map_in_hand", "detail", "object", "warm", "detail"),
    (337, 359, "bird_over_ridge", "wide", "animal", "muted", "transition"),
    (359, 384, "night_bus_closer", "wide", "vehicle", "warm", "closer"),
)
# Every cut, read frame by frame off the reference (2026-12-26). FRAMES: shot -> frame -> the
# tracks that are not at rest on that frame (held until the next frame listed; {} = at rest).
# How each number was found:
# - motionSmear / blur of an entering or leaving frame: the shot's settled reference frame held
#   still through the renderer with candidate pairs, matched to the reference frame's detail
#   across and up (13 smear copies alone cannot go as soft as the reference; with blur they do);
# - brightness / contrast / saturate: the settled frame put through candidate values (CSS order,
#   clamped) and matched to the reference frame's brightness distribution and mean colour;
# - scale of a leaving frame (anchorX / anchorY: the point it is pushed in towards): the
#   settled frame enlarged, best correlation; radialSmear by eye; scale on a smeared,
#   blurred or sliced frame is just large enough to keep the picture's faded edges and gaps
#   out of the frame (not measured).
# The pattern the reference repeats: the OUTGOING shot is pushed in and crushed dark, or sliced
# and smeared, on its last frame(s); the entering shot arrives over-contrasted or smeared and
# dim, and settles in 3-5 frames.
SMEAR_OUT = {"sliceAmount": 0.9, "motionSmear": 82, "scale": 1.16}
UP = {"smearAngle": 90}  # the whip between the mountain and the friends runs up and down
FRAMES: dict[str, dict[int, dict[str, float]]] = {
    # grey and swirled before a pale wash in the reference: grey and smeared here (flagged)
    "walker_into_mist": {97: {"contrast": 0.42, "radialSmear": 0.9}, 99: {}},
    "clouded_ridge_glimpse": {101: {"saturate": 0.5}, 102: {"saturate": 0.9}, 103: {}},
    # runs one frame on, blurred, under the traveler's see-through first frame
    # (112 = 0.56 x stream + 0.52 x traveler, fitted; the blur by eye on a render)
    "rain_swollen_stream": {
        107: {"radialSmear": 0.91}, 108: {"radialSmear": 0.5}, 109: {"radialSmear": 0.2}, 110: {},
        112: {"blur": 10, "brightness": 1.08, "scale": 1.04},
    },
    "traveler_by_river": {112: {"blur": 18, "brightness": 1.08, "opacity": 0.5}, 113: {}},
    "feet_on_rain_path": {
        118: {"blur": 20, "brightness": 1.15, "scale": 1.12}, 119: {},
        123: {"motionSmear": 300, "blur": 10, "brightness": 0.95, "scale": 1.18},
    },
    # the whip into the steps: 124-126 are other blurred footage in the reference (flagged)
    "cliffside_steps": {
        124: {"motionSmear": 300, "blur": 10, "brightness": 0.79, "scale": 1.18},
        125: {"motionSmear": 300, "blur": 20, "brightness": 0.73, "scale": 1.18},
        126: {"motionSmear": 200, "blur": 8, "brightness": 0.73, "scale": 1.12},
        127: {"motionSmear": 150, "blur": 6, "brightness": 0.83, "scale": 1.1},
        128: {"motionSmear": 50, "brightness": 0.88, "scale": 1.03},
        129: {"motionSmear": 20, "brightness": 0.95, "scale": 1.01},
        130: {"motionSmear": 10, "brightness": 0.99}, 131: {},
        147: {"contrast": 1.15, "saturate": 0.75},
        # pushed into its top left corner (how far: by eye on a render)
        148: {"blur": 20, "brightness": 0.76, "contrast": 2.85, "saturate": 0.4, "scale": 2.2,
              "anchorX": 0, "anchorY": 0},
    },
    "road_traffic_from_scooter": {
        149: {"radialSmear": 0.91, "blur": 8,
              "brightness": 0.98, "contrast": 2.15, "saturate": 0.35},
        150: {"radialSmear": 0.45, "blur": 4,
              "brightness": 1.06, "contrast": 1.2, "saturate": 0.75},
        151: {"radialSmear": 0.1, "brightness": 0.8, "contrast": 1.05, "saturate": 0.85},
        152: {"brightness": 0.86, "saturate": 0.95}, 153: {},
        170: SMEAR_OUT,
    },
    "open_field_in_fog": {
        171: {"motionSmear": 300, "blur": 20, "scale": 1.18},
        172: {"motionSmear": 200, "blur": 8, "scale": 1.1},
        173: {"motionSmear": 50, "scale": 1.03}, 174: {"motionSmear": 20, "scale": 1.01}, 175: {},
        # crushed dark over its last three frames (no push: the sign that slides in is footage)
        193: {"brightness": 1.02, "contrast": 1.15, "saturate": 0.8},
        194: {"brightness": 0.98, "contrast": 1.7, "saturate": 0.5},
        195: {"brightness": 0.88, "contrast": 2.5, "saturate": 0.4},
    },
    "passenger_ride_in_rain": {
        196: {"radialSmear": 0.91, "blur": 8, "brightness": 0.9, "contrast": 2.3, "saturate": 0.45},
        197: {"radialSmear": 0.45, "blur": 4,
              "brightness": 1.02, "contrast": 1.35, "saturate": 0.75},
        198: {"radialSmear": 0.1, "brightness": 0.8, "contrast": 1.1, "saturate": 0.85},
        199: {"brightness": 0.88}, 200: {},
        219: {**SMEAR_OUT, "brightness": 1.5},
    },
    # the bus alone ENTERS sliced, for two frames
    "roadside_bus": {
        220: {"sliceAmount": 1, "motionSmear": 150, "brightness": 1.7, "scale": 1.18}, 222: {},
    },
    "roadside_landmark": {
        243: {"motionSmear": 150, "blur": 6, "brightness": 2.2, "scale": 1.1},
        244: {"motionSmear": 150, "blur": 6, "scale": 1.1},
        245: {"motionSmear": 50, "brightness": 0.85, "scale": 1.03},
        246: {"motionSmear": 20, "brightness": 0.87, "scale": 1.01},
        247: {"brightness": 0.97}, 248: {},
        265: {**SMEAR_OUT, "brightness": 1.6},
    },
    "green_mountain_profile": {
        266: {"motionSmear": 300, "blur": 30, "brightness": 1.28, "scale": 1.2},
        267: {"motionSmear": 150, "blur": 6, "brightness": 1.11, "scale": 1.1},
        268: {"motionSmear": 50, "scale": 1.03}, 269: {"motionSmear": 20, "scale": 1.01}, 270: {},
        # dims, then whips away upwards; 287-288 are other dark footage in the reference
        284: {**UP, "motionSmear": 10, "brightness": 0.82, "scale": 1.01},
        285: {**UP, "blur": 10, "brightness": 0.62, "scale": 1.06},
        286: {**UP, "motionSmear": 300, "blur": 40, "brightness": 0.53, "scale": 1.4},
        287: {**UP, "motionSmear": 300, "blur": 40, "brightness": 0.38, "scale": 1.4},
        288: {**UP, "motionSmear": 300, "blur": 40, "brightness": 0.51, "scale": 1.4},
    },
    "friends_at_green_overlook": {
        289: {**UP, "motionSmear": 300, "blur": 20, "brightness": 0.63, "scale": 1.35},
        290: {**UP, "motionSmear": 150, "blur": 6, "brightness": 0.86, "scale": 1.16},
        291: {**UP, "motionSmear": 100, "brightness": 0.9, "scale": 1.1},
        292: {**UP, "motionSmear": 50, "brightness": 0.95, "scale": 1.05},
        293: {**UP, "motionSmear": 10, "scale": 1.01}, 294: {},
        # under the early window (below) it dims, lifts and is crushed dark and colourless
        307: {"brightness": 0.98}, 308: {"brightness": 0.95}, 309: {"brightness": 0.92},
        310: {"brightness": 0.92}, 311: {"brightness": 0.96, "contrast": 1.1, "saturate": 0.9},
        312: {"brightness": 0.9, "contrast": 2, "saturate": 0.55},
        313: {"brightness": 0.74, "contrast": 4.9, "saturate": 0.25},
    },
    # The map shot's phone screen shows EARLY (306-313): a leaning window at the screen's own
    # place (SCREEN, corners read off frame 312) fades in over the friends shot, grey; the cut
    # at 314 opens it to the whole picture, in colour, out of focus and dim for four frames.
    # Opacity from how much of the friends shot's colour is left inside the window. Its last
    # two frames (335-336) carry the glitch before the flash.
    "map_in_hand": {
        306: {"opacity": 0.11, "brightness": 1.03, "saturate": 0.1},
        307: {"opacity": 0.3, "brightness": 0.9, "saturate": 0.1},
        308: {"opacity": 0.41, "brightness": 0.88, "saturate": 0.1},
        309: {"opacity": 0.6, "brightness": 0.84, "saturate": 0.1},
        310: {"opacity": 0.74, "brightness": 0.87, "saturate": 0.1},
        311: {"opacity": 0.98, "brightness": 0.95, "saturate": 0.1},
        312: {"brightness": 1.04, "saturate": 0.1},
        313: {"brightness": 0.84, "contrast": 1.35, "saturate": 0.1},
        314: {"blur": 20, "brightness": 0.9, "contrast": 1.15, "saturate": 0.55, "scale": 1.08},
        315: {"blur": 10, "brightness": 0.8, "contrast": 1.1, "saturate": 0.7, "scale": 1.04},
        316: {"blur": 5, "brightness": 0.74, "contrast": 1.05, "saturate": 0.95, "scale": 1.02},
        317: {"brightness": 0.82}, 318: {"brightness": 0.94}, 319: {},
        335: {"sliceAmount": 0.75, "motionSmear": 82, "brightness": 1.25, "scale": 1.14},
    },
    # enters sliced and smeared, then comes up out of the dark
    "night_bus_closer": {
        359: {"sliceAmount": 1, "motionSmear": 300, "brightness": 1.34, "contrast": 1.85,
              "saturate": 0.4, "scale": 1.18},
        360: {"brightness": 0.18}, 361: {"brightness": 0.3}, 362: {"brightness": 0.42},
        363: {"brightness": 0.65}, 364: {"brightness": 0.9}, 365: {},
    },
}  # fmt: skip
AT_REST = {"motionSmear": 0, "blur": 0, "brightness": 1, "contrast": 1, "saturate": 1, "scale": 1,
           "opacity": 1, "radialSmear": 0, "sliceAmount": 0, "smearAngle": 0, "anchorX": 0.5,
           "anchorY": 0.5}  # fmt: skip
SLICES = {  # sliced shots: the seed of their bands
    "road_traffic_from_scooter": 170, "passenger_ride_in_rain": 219, "roadside_bus": 220,
    "roadside_landmark": 265, "map_in_hand": 335, "night_bus_closer": 359,
}  # fmt: skip
SCREEN = ((0.500, 0.231), (0.660, 0.378), (0.502, 0.826), (0.361, 0.698))
# A pale wash over the walker's last two frames (99-100): half of this colour, inside this
# box (frame 99 against half of frame 96 plus half a colour, fitted per channel).
WASH = ("#E9FAC4", 0.5, (0.031, 0.017, 0.969, 0.923))
# White over the whole picture where a sliced frame is washed out, not just brighter (how far
# its darkest tones are lifted): (frame, share of white).
WHITEN = ((170, 0.27), (265, 0.3))
# The landmark fades in over the bus before its shot (236-242): a cut-out of that shot's
# subject, opacity per frame judged by eye against the bus behind it.
GHOST = (0.1, 0.25, 0.4, 0.55, 0.8, 0.9, 1)
# The bird's window (frames 338-358): its top and bottom edge at 29 columns on every frame,
# read off the reference where the dark surround meets the picture. It closes in with wavy
# edges, straightens and opens again; on 358 a second, half-clear surround shows inside it.
WINDOW: dict[str, Any] = json.loads(
    Path(__file__).with_name("travel_v30_window.json").read_text("utf-8")
)
SURROUND = "#292D31"
LAST_BARS = (0.179, 0.82, 0.43)  # frame 358's inner surround: top edge, bottom edge, opacity

# The camera viewfinder drawn over the friends shot (290-313), read off the reference enlarged
# (the darkest value of twelve frames keeps the marks and drops the moving picture): boxes in
# the reference's pixels (1280 x 602) as x0, y0, x1, y1. Corner brackets, a battery (outline,
# charge, tip) and a tape (outline, a tick between its reels) are bars; REELS are rings (centre,
# outer and inner radius); LIGHT is the REC light, lit on 294-303 only, white then warm.
VIEWFINDER = (
    (128, 59, 159, 60.6), (128, 59, 129.6, 89), (1122, 59, 1152, 60.6), (1150.4, 59, 1152, 89),
    (128, 540, 159, 541.6), (128, 512, 129.6, 541.6), (1122, 540, 1152, 541.6),
    (1150.4, 512, 1152, 541.6),
    (1122.9, 66.1, 1142.2, 67.3), (1122.9, 73.7, 1142.2, 74.9), (1122.9, 66.1, 1124.1, 74.9),
    (1141, 66.1, 1142.2, 74.9), (1124.7, 67.9, 1139.5, 73), (1142.2, 68.5, 1145, 72.5),
    (1125, 526.2, 1143.8, 527.3), (1125, 533.7, 1143.8, 534.8), (1125, 526.2, 1126.1, 534.8),
    (1142.7, 526.2, 1143.8, 534.8), (1133.9, 529, 1135.1, 532.2),
)  # fmt: skip
REELS = ((1129.9, 530.4, 2.9, 1.6), (1139, 530.4, 2.9, 1.6))
LIGHT = (139.5, 70, 3.8, ((294, 300, "#F3F3F4"), (300, 304, "#FBF1EB")))
# The marks ride the whip in: smeared up and down with the picture on 290 and 292 (drawn faint
# there, flagged), sharp on 291 and from 293.
MARKS_OPACITY = ((290, 0.3), (291, 0.9), (292, 0.6), (293, 0.9))

WHITE, DIM = "#EDEDE6", "#D0D0C9"
CAPTIONS = (
    # id, first frame, end frame, text, colour, size, weight, centre x, centre y
    ("label_story", 0, 76, "STORY", WHITE, 0.030, 400, 0.0745, 0.0707),
    ("label_reel", 0, 76, "REEL", WHITE, 0.030, 700, 0.123, 0.0707),
    ("label_post", 0, 76, "POST", WHITE, 0.030, 400, 0.166, 0.0707),
    ("camera_rate_opener", 0, 76, "30", WHITE, 0.049, 700, 0.8924, 0.069),
    ("camera_rate_unit", 0, 76, "FPS", WHITE, 0.034, 400, 0.930, 0.072),
    (
        "quote_first",
        0,
        76,
        "WHEN THE WORLD GROWS LOUDER, LISTEN TO THE SILENCE.",
        WHITE,
        0.021,
        600,
        0.5004,
        0.9107,
    ),
    ("quote_second", 0, 76, "THAT'S WHERE PEACE FINDS YOU.", WHITE, 0.021, 600, 0.5005, 0.9373),
    ("place_name", 76, 101, "Singhagad", WHITE, 0.032, 700, 0.1476, 0.1255),
    ("place_kind", 76, 101, "Fort", DIM, 0.032, 400, 0.2054, 0.1255),
    ("weather", 76, 101, "Rainy days", WHITE, 0.033, 700, 0.8625, 0.113),
    ("diary_city", 76, 101, "Pune", WHITE, 0.031, 700, 0.1168, 0.889),
    ("diary_word", 76, 101, "Diary", DIM, 0.031, 400, 0.159, 0.889),
    ("resolution", 314, 337, "1080p", WHITE, 0.045, 700, 0.124, 0.106),
    ("city_tag", 314, 337, "pune", DIM, 0.034, 600, 0.875, 0.084),
    ("camera_rate_detail", 314, 337, "30 FPS", WHITE, 0.040, 700, 0.127, 0.904),
    ("year", 314, 337, "2026", WHITE, 0.046, 700, 0.8808, 0.8716),
    # the viewfinder over the friends shot (the counter is too small to read: a stand-in)
    ("viewfinder_rec", 290, 314, "REC", "#FFFFFF", 0.0175, 400, 0.1219, 0.1163),
    ("viewfinder_counter", 290, 314, "00:00:10:08", "#FFFFFF", 0.0101, 400, 0.1182, 0.8857),
    ("viewfinder_motto", 290, 314, "EAT | SHOOT | REPEAT", "#FFFFFF", 0.019, 400, 0.499, 0.9016),
    ("code", 359, 384, "csn", WHITE, 0.039, 700, 0.118, 0.117),
    ("way_home", 359, 384, "back to home", "#F2C6A4", 0.039, 700, 0.4985, 0.932),
)


def track(start: int, *points: tuple[int, float]) -> list[dict[str, Any]]:
    return [{"tMs": ms(frame) - ms(start), "v": value} for frame, value in points]


def steps(start: int, *points: tuple[int, float]) -> list[dict[str, Any]]:
    """Like `track`, each value held until the next frame named."""
    return [{**key, "ease": "hold"} for key in track(start, *points)]


def frame_tracks(start: int, rows: dict[int, dict[str, float]]) -> dict[str, Any]:
    """FRAMES rows as hold tracks for a layer that starts on frame `start`."""
    lead: list[tuple[int, dict[str, float]]] = [(start, {})] if min(rows) > start else []
    return {
        key: steps(start, *((n, row.get(key, rest)) for n, row in (*lead, *rows.items())))
        for key, rest in AT_REST.items()
        if any(key in row for row in rows.values())
    }


def ring(hole: float) -> list[list[float]]:
    """A ring filling its box as one polygon: the outer circle, then the inner one (`hole` of
    the radius) the other way round, which the non-zero fill rule leaves open."""
    turn = [(math.cos(math.tau * i / 30) / 2, math.sin(math.tau * i / 30) / 2) for i in range(31)]
    return [
        *([round(0.5 + x, 3), round(0.5 + y, 3)] for x, y in turn),
        *([round(0.5 + x * hole, 3), round(0.5 + y * hole, 3)] for x, y in reversed(turn)),
    ]


def surround(name: str, frame: int, top: list[float], bottom: list[float]) -> dict[str, Any]:
    """The dark frame round the bird's window on one frame, as ONE shape: everything above the
    top edge and below the bottom edge, joined outside the picture's left side."""
    xs = [-0.02, *WINDOW["columns"][1:-1], 1.02]
    points = [
        [-0.02, -0.02], [1.02, -0.02],
        *([x, y] for x, y in reversed(list(zip(xs, top, strict=True)))),
        *([x, y] for x, y in zip(xs, bottom, strict=True)),
        [1.02, 1.02], [-0.02, 1.02],
    ]  # fmt: skip
    return {
        "id": name, "type": "shape", "startMs": ms(frame), "endMs": ms(frame + 1), "zIndex": 21,
        "fill": {"kind": "solid", "color": SURROUND},
        "clip": {"shape": "polygon", "points": points},
        # a clip at progress 1 is no clip at all: just under it, the shape as given
        "tracks": {"clipProgress": [{"tMs": 0, "v": 0.9999}]},
    }  # fmt: skip


def template() -> dict[str, Any]:
    layers = []
    for depth, (start, end, name, shot, subject, mood, role) in enumerate(SHOTS):
        layer = video(name, start, end, shot, subject, mood, role)
        layer["zIndex"] = depth
        if name in FRAMES:
            layer["tracks"] = frame_tracks(start, FRAMES[name])
        if name in SLICES:
            layer["slices"] = {"count": 14, "seed": SLICES[name]}
        if name == "map_in_hand":
            # its first eight frames show through the early window only (a clip at progress 1
            # is no clip at all: just under it, the shape as given)
            layer["clip"] = {"shape": "polygon", "points": [list(point) for point in SCREEN]}
            layer["tracks"]["clipProgress"] = steps(start, (start, 0.9999), (314, 1))
        if name == "bird_over_ridge":
            # whole frame under the flash (337), then the box round its window frame by frame
            # (the surround shapes above carve the wavy edges out of it)
            boxes = [(n, min(e["top"]), max(e["bottom"])) for n, e in WINDOW["frames"].items()]
            layer["mask"] = {"keyframes": [
                {"tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1, "ease": "hold"},
                *({"tMs": ms(int(n)) - ms(start), "x": 0, "y": top, "w": 1,
                   "h": round(bottom - top, 4), "ease": "hold"} for n, top, bottom in boxes),
            ]}  # fmt: skip
        if name == "night_bus_closer":
            layer["tracks"]["opacity"] = track(start, (359, 1), (379, 1), (384, 0))
        layers.append(layer)

    # Letter centres and size read off the reference's settled title (cap height 0.153).
    centres = (0.3172, 0.3844, 0.4551, 0.5274, 0.5997, 0.6809)
    for i, (char, begin) in enumerate(zip("RANDOM", (9, 10, 13, 6, 3, 16), strict=True)):
        letter = title(
            f"main_letter_{i}", begin, 75, char, "#F2F1ED", 0.18, "Arial Black", 900,
            x=centres[i], y=0.3472,
        )  # fmt: skip
        letter["style"]["scaleY"] = 1.153
        letter["zIndex"] = 25
        letter["tracks"] = {
            "opacity": track(begin, (begin, 0.22), (begin + 2, 0.95), (22, 0.56), (27, 1))
        }
        layers.append(letter)
    # A bold brush script in the reference: the bundled hand-drawn face, slanted, is nearest.
    handwritten = title("day", 13, 76, "day", "#F3CE5B", 0.15, "Marker Felt", 700, x=0.287, y=0.253)
    handwritten["style"]["italic"] = True
    handwritten["zIndex"] = 25
    handwritten["clip"] = {"shape": "rect", "dir": "left"}
    handwritten["tracks"] = {"clipProgress": track(13, (13, 0.3), (25, 0.75), (29, 1))}
    layers.append(handwritten)
    # The reference's small on-screen captions, each measured on a still of its shot.
    for name, start, end, words, color, size, weight, x, y in CAPTIONS:
        caption = title(name, start, end, words, color, size, "Arial", weight, x=x, y=y)
        caption["zIndex"] = 25
        if name in ("viewfinder_rec", "viewfinder_counter"):  # part of the picture, not words
            caption.update(editable=False)
        if name.startswith("viewfinder"):
            caption["tracks"] = {"opacity": steps(290, *MARKS_OPACITY)}
        layers.append(caption)
    for name, start, end, color, box in (
        ("label_underline", 0, 76, "#EDEDE6", (0.1034, 0.0865, 0.0391, 0.0033)),
        ("code_bar", 359, 384, "#E8483F", (0.0972, 0.095, 0.0023, 0.045)),
    ):
        layers.append({
            "id": name, "type": "shape", "startMs": ms(start), "endMs": ms(end), "zIndex": 25,
            "fill": {"kind": "solid", "color": color},
            "geometry": {"keyframes": [
                {"tMs": 0, "x": box[0], "y": box[1], "w": box[2], "h": box[3]}]},
        })  # fmt: skip
    lx, ly, lr, lit = LIGHT
    marks: list[tuple[str, int, int, str, tuple[float, ...], dict[str, Any] | None]] = [
        *((f"viewfinder_{i}", 290, 314, "#FFFFFF", box, None) for i, box in enumerate(VIEWFINDER)),
        *((f"viewfinder_reel_{i}", 290, 314, "#FFFFFF", (cx - r, cy - r, cx + r, cy + r),
           {"shape": "polygon", "points": ring(hole / r)})
          for i, (cx, cy, r, hole) in enumerate(REELS)),
        # a disc is a circle clip over a square: at 0.7071 of the diagonal it touches the sides
        *((f"viewfinder_light_{start}", start, end, colour,
           (lx - lr, ly - lr, lx + lr, ly + lr), {"shape": "ellipse"})
          for start, end, colour in lit),
    ]  # fmt: skip
    for name, start, end, colour, (x0, y0, x1, y1), clip in marks:
        shown = steps(start, *MARKS_OPACITY) if start == 290 else [{"tMs": 0, "v": 0.9}]
        mark: dict[str, Any] = {
            "id": name, "type": "shape", "startMs": ms(start), "endMs": ms(end), "zIndex": 25,
            "fill": {"kind": "solid", "color": colour},
            "geometry": {"keyframes": [{
                "tMs": 0, "x": round(x0 / 1280, 5), "y": round(y0 / 602, 5),
                "w": round((x1 - x0) / 1280, 5), "h": round((y1 - y0) / 602, 5)}]},
            "tracks": {"opacity": shown},
        }  # fmt: skip
        if clip:
            mark.update(clip=clip)
            progress = 0.7071 if clip["shape"] == "ellipse" else 0.9999
            mark["tracks"]["clipProgress"] = [{"tMs": 0, "v": progress}]
        layers.append(mark)
    silhouette = video("walker_negative", 75, 76, "wide", "person", "cool", "transition")
    silhouette.update(zIndex=26, cutout={"subject": "person", "continues": "walker_into_mist"})
    silhouette["tracks"] = {"invert": [{"tMs": 0, "v": 1}]}
    ghost = video("landmark_ghost", 236, 243, "wide", "object", "cool", "transition")
    ghost.update(
        zIndex=26,
        cutout={"subject": "object", "continues": "roadside_landmark",
                "subjectBox": {"x": 0.36, "y": 0.14, "w": 0.5, "h": 0.75}},
        tracks={"opacity": steps(236, *((236 + k, v) for k, v in enumerate(GHOST)))},
    )  # fmt: skip
    # one of the friends stays in FRONT of the early window: cut out of their own shot
    front = video("friends_in_front", 306, 314, "wide", "people", "cool", "transition")
    front.update(
        zIndex=26,
        cutout={"subject": "person", "continues": "friends_at_green_overlook",
                "subjectBox": {"x": 0.47, "y": 0.5, "w": 0.21, "h": 0.47}},
        tracks=frame_tracks(306, {306: {}, **{
            n: row for n, row in FRAMES["friends_at_green_overlook"].items() if n > 306}}),
    )  # fmt: skip
    colour, share, (x, y, w, h) = WASH
    wash = {
        "id": "wash_99", "type": "shape", "startMs": ms(99), "endMs": ms(101), "zIndex": 27,
        "fill": {"kind": "solid", "color": colour},
        "geometry": {"keyframes": [{"tMs": 0, "x": x, "y": y, "w": w, "h": h}]},
        "tracks": {"opacity": [{"tMs": 0, "v": share}]},
    }  # fmt: skip
    whites = [
        {
            "id": f"white_{frame}", "type": "shape", "startMs": ms(frame), "endMs": ms(frame + 1),
            "zIndex": 30, "fill": {"kind": "solid", "color": "#FFFFFF"},
            "tracks": {"opacity": [{"tMs": 0, "v": share}]},
        }
        for frame, share in WHITEN
    ]  # fmt: skip
    # the reference ends on its maker's handle; the template's default is a placeholder
    credit = title("end_credit", 386, 423, "YOUR.NAME", "#F5F1EB", 0.060, "Arial", 900)
    credit.update(zIndex=25, tracks={"opacity": track(386, (386, 0.5), (388, 1), (422, 1))})
    # A white flash hides the cut into the bird's window and whitens its picture for six more
    # frames, and once more on its last (share of white per frame, from the window's sky against
    # its settled colour). It lies UNDER the surround, which stays dark throughout.
    flash = {
        "id": "flash_337", "type": "shape", "startMs": ms(337), "endMs": ms(359), "zIndex": 20,
        "fill": {"kind": "solid", "color": "#FFFFFF"},
        "tracks": {"opacity": steps(
            337, (337, 0.98), (338, 0.77), (339, 0.45), (340, 0.27), (341, 0.14), (342, 0.07),
            (343, 0.03), (344, 0), (358, 0.16),
        )},
    }  # fmt: skip
    window = [
        surround(f"window_{n}", int(n), edges["top"], edges["bottom"])
        for n, edges in WINDOW["frames"].items()
    ]
    top, bottom, opacity = LAST_BARS
    bars = surround("window_358_bars", 358, [top] * 29, [bottom] * 29)
    bars["tracks"]["opacity"] = [{"tMs": 0, "v": opacity}]
    layers.extend([silhouette, ghost, front, wash, *whites, credit, flash, *window, bars])
    return {
        "schemaVersion": "1.1", "id": "travel_v30", "kind": "template",
        "meta": {"title": "A random day on the road", "durationMs": ms(END), "fps": 30,
                 "width": 2296, "height": 1080, "styleFamily": "wide-ride-glitch"},
        "background": {"type": "solid", "color": "#000000"},
        "provenance": {"createdBy": "hand"},
        "assets": [], "layers": layers,
        "warnings": [
            {"code": "FONT_APPROXIMATED", "layerId": "day",
             "message": "Editable text and a staggered reveal approximate the original lettering."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "weather",
             "message": "The small cloud icon beside the caption is not drawn."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "walker_into_mist",
             "message": "The swirl over this shot's last frames before the wash is not drawn: "
                        "a grey, smeared picture stands in."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "cliffside_steps",
             "message": "The whip into this shot passes through other blurred footage; the "
                        "entering shot, smeared and darkened, stands in."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "green_mountain_profile",
             "message": "The whip out of this shot passes through other dark footage; this "
                        "shot and the next, smeared and darkened, stand in."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "friends_in_front",
             "message": "The tree and grass that also stay in front of the early window are "
                        "not cut out; one person is."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "viewfinder_rec",
             "message": "The viewfinder marks smear with the picture on two frames and this "
                        "word breaks up on its last two; drawn faint there, and whole."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "roadside_bus",
             "message": "Deterministic slices approximate the source's layered glitch textures."},
        ],
        "music": {"assetId": None, "beatsMs": []},
    }  # fmt: skip


if __name__ == "__main__":
    doc = template()
    apply_same_clip(doc, "travel_v30")
    validate_project(doc)
    output = Path(__file__).parents[1] / "travel_v30.json"
    output.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
