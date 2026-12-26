"""V30's small fixed graphics as shape layers: the camera viewfinder over the friends shot and
the rain cloud beside the weather caption. Both were read off the reference enlarged, on the
darkest value each pixel takes over a dozen frames (that keeps a fixed mark and drops the
moving picture). Every place is in the reference's pixels (1280 x 602)."""

from __future__ import annotations

import math
from typing import Any

from travel_v10 import ms

Point = tuple[float, float]
Keys = list[dict[str, Any]]

# The viewfinder (frames 290-313), boxes as x0, y0, x1, y1. Corner brackets, a battery (outline,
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

# The rain cloud (frames 76-100): a thin outline made of five circles' arcs (cx, cy, r) over a
# flat base with a break in it, the front bump's other half as a line inside, and two rows of
# slanted dashes (top y, bottom y, first dash's top x, how many).
ICON_BOX = (1014, 56, 1050, 86)
LOBE, BUMP, CROWN = (1019.7, 71, 3.3), (1025.2, 67.7, 4.4), (1031.6, 64.6, 5.9)
SHOULDER, CHEEK = (1038.4, 66.1, 4.9), (1043.2, 70, 4)
BASE_BREAK = ((1039, 74.2), (1040.2, 74.2))
STROKE = 1.4
RAIN = ((76.2, 79.3, 1022.1, 6), (80, 83.2, 1025.2, 4))
RAIN_STEP, RAIN_WEIGHT = 4.5, 1.3


def shape(
    name: str, start: int, end: int, colour: str, box: tuple[float, ...], opacity: Keys,
    clip: dict[str, Any] | None = None,
) -> dict[str, Any]:  # fmt: skip
    x0, y0, x1, y1 = box
    layer: dict[str, Any] = {
        "id": name, "type": "shape", "startMs": ms(start), "endMs": ms(end), "zIndex": 25,
        "fill": {"kind": "solid", "color": colour},
        "geometry": {"keyframes": [{
            "tMs": 0, "x": round(x0 / 1280, 5), "y": round(y0 / 602, 5),
            "w": round((x1 - x0) / 1280, 5), "h": round((y1 - y0) / 602, 5)}]},
        "tracks": {"opacity": opacity},
    }  # fmt: skip
    if clip:
        # a disc is a circle clip over a square: at 0.7071 of the diagonal it touches the sides;
        # any other shape is shown whole (at 1 a clip is not drawn at all)
        progress = 0.7071 if clip["shape"] == "ellipse" else 0.9999
        layer.update(clip=clip)
        layer["tracks"]["clipProgress"] = [{"tMs": 0, "v": progress}]
    return layer


def ring(hole: float) -> list[list[float]]:
    """A ring filling its box as one polygon: the outer circle, then the inner one (`hole` of
    the radius) the other way round, which the non-zero fill rule leaves open."""
    turn = [(math.cos(math.tau * i / 30) / 2, math.sin(math.tau * i / 30) / 2) for i in range(31)]
    return [
        *([round(0.5 + x, 3), round(0.5 + y, 3)] for x, y in turn),
        *([round(0.5 + x * hole, 3), round(0.5 + y * hole, 3)] for x, y in reversed(turn)),
    ]


def viewfinder(shown: Keys) -> list[dict[str, Any]]:
    lx, ly, lr, lit = LIGHT
    lit_keys = [{"tMs": 0, "v": 0.9}]
    return [
        *(shape(f"viewfinder_{i}", 290, 314, "#FFFFFF", box, list(shown))
          for i, box in enumerate(VIEWFINDER)),
        *(shape(f"viewfinder_reel_{i}", 290, 314, "#FFFFFF", (cx - r, cy - r, cx + r, cy + r),
                list(shown), {"shape": "polygon", "points": ring(hole / r)})
          for i, (cx, cy, r, hole) in enumerate(REELS)),
        *(shape(f"viewfinder_light_{start}", start, end, colour,
                (lx - lr, ly - lr, lx + lr, ly + lr), list(lit_keys), {"shape": "ellipse"})
          for start, end, colour in lit),
    ]  # fmt: skip


def arc(circle: tuple[float, float, float], a0: float, a1: float, n: int) -> list[Point]:
    """`n` points along a circle from angle a0 to a1 (degrees, -90 = top, the picture's y down)."""
    cx, cy, r = circle
    turns = (math.radians(a0 + (a1 - a0) * i / (n - 1)) for i in range(n))
    return [(cx + r * math.cos(a), cy + r * math.sin(a)) for a in turns]


def stroke(line: list[Point], width: float) -> list[Point]:
    """A line of `width` as a polygon: one side out, the other side back."""
    sides: tuple[list[Point], list[Point]] = ([], [])
    for i, (x, y) in enumerate(line):
        (ax, ay), (bx, by) = line[max(i - 1, 0)], line[min(i + 1, len(line) - 1)]
        along = math.hypot(bx - ax, by - ay)
        nx, ny = (ay - by) / along * width / 2, (bx - ax) / along * width / 2
        sides[0].append((x + nx, y + ny))
        sides[1].append((x - nx, y - ny))
    return [*sides[0], *reversed(sides[1])]


def comb(pieces: list[list[Point]]) -> list[Point]:
    """Separate pieces as ONE polygon: each is walked round from its first corner, then the
    way from first corner to first corner is walked back, which encloses nothing."""
    there = [point for piece in pieces for point in (*piece, piece[0])]
    return [*there, *(piece[0] for piece in reversed(pieces[1:-1]))]


def rain_cloud(colour: str, shown: Keys) -> list[dict[str, Any]]:
    x0, y0, x1, y1 = ICON_BOX
    lean = RAIN_WEIGHT / 2 / math.sqrt(2)
    dashes = [
        [(x - (bottom - top) - lean, bottom - lean), (x - (bottom - top) + lean, bottom + lean),
         (x + lean, top + lean), (x - lean, top - lean)]
        for top, bottom, first, count in RAIN
        for x in (first + RAIN_STEP * i for i in range(count))
    ]  # fmt: skip
    lines = {
        "right": [BASE_BREAK[1], *arc(CHEEK, 90, -92, 8), *arc(SHOULDER, -28, -114, 4),
                  *arc(CROWN, -40, -90, 3)],
        "left": [*arc(CROWN, -90, -170, 4), *arc(BUMP, -104, -181, 4), *arc(LOBE, -90, -270, 7),
                 BASE_BREAK[0]],
        "inner": arc(BUMP, -85, 0, 5),
    }  # fmt: skip
    outlines = {f"weather_cloud_{name}": stroke(line, STROKE) for name, line in lines.items()}
    return [
        shape(name, 76, 101, colour, ICON_BOX, list(shown), {"shape": "polygon", "points": [
            [round((x - x0) / (x1 - x0), 4), round((y - y0) / (y1 - y0), 4)] for x, y in points]})
        for name, points in {**outlines, "weather_rain": comb(dashes)}.items()
    ]  # fmt: skip
