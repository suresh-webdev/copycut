"""V26 measured one-source reveals, trail foregrounds and closing four-shot collage."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from subject_boxes import apply as apply_subject_boxes
from travel_v10 import ms, video

from copycut_schema import validate_project

END_FRAME = 441
BEATS = (
    29,
    563,
    1109,
    1654,
    2212,
    2711,
    3222,
    3849,
    4394,
    5068,
    5741,
    6298,
    6844,
    7390,
    7935,
    8469,
    9015,
    9433,
    9851,
    10385,
    10931,
)
Box = tuple[float, float, float, float]
FULL: Box = (0.0, 0.0, 1.0, 1.0)


def take(
    name: str,
    start: int,
    end: int,
    subject: str,
    mood: str,
    role: str,
    *,
    size: str = "wide",
    z: int = 0,
    box: Box = FULL,
) -> dict[str, Any]:
    layer = video(name, start, end, size, subject, mood, role, box)
    layer["zIndex"] = z
    return layer


def time(layer: dict[str, Any], frame: int) -> int:
    return ms(frame) - layer["startMs"]


def reveal(
    layer: dict[str, Any], boxes: tuple[tuple[int, Box, str], ...], *, geometry: bool = False
) -> dict[str, Any]:
    keys = [
        {"tMs": time(layer, frame), "x": x, "y": y, "w": w, "h": h, "ease": ease}
        for frame, (x, y, w, h), ease in boxes
    ]
    if geometry:
        layer["geometry"]["keyframes"] = keys
    else:
        layer["mask"] = {"keyframes": keys}
    return layer


def foreground(
    name: str, target: str, start: int, end: int, subject: str = "person"
) -> dict[str, Any]:
    layer = take(name, start, end, subject, "neutral", "transition", size="medium", z=12)
    layer["cutout"] = {"subject": subject, "continues": target}
    return layer


def defocus(layer: dict[str, Any], start: int, end: int, first: float, last: float) -> None:
    start_ms = time(layer, start)
    keys = [{"tMs": 0, "v": 0, "ease": "hold"}] if start_ms and first else []
    keys.extend([{"tMs": start_ms, "v": first}, {"tMs": time(layer, end), "v": last}])
    layer.setdefault("tracks", {})["blur"] = keys


def opening() -> list[dict[str, Any]]:
    entry = take("trail_entrance", 0, 81, "people", "cool", "opener")
    reveal(entry, (
        (0, (0, 49 / 144, 1, 48 / 144), "hold"),
        (17, (0, 35 / 144, 1, 74 / 144), "hold"),
        (33, (0, 19 / 144, 1, 106 / 144), "hold"),
        (50, FULL, "hold"),
        (65, (0.133, 0.134, 0.734, 0.732), "hold"),
        (71, (0.213, 0.206, 0.574, 0.588), "hold"),
    ))  # fmt: skip
    reveal(entry, (
        (0, FULL, "hold"),
        (65, (0.133, 0.134, 0.734, 0.732), "hold"),
        (71, (0.213, 0.206, 0.574, 0.588), "hold"),
    ), geometry=True)  # fmt: skip
    gesture = take("forest_gesture", 94, 156, "person", "cool", "people", size="medium")
    windows = (11, 12, 8, 9, 5, 6, 2, 3)
    gesture["clip"] = {
        "shape": "tiles",
        "cols": 16,
        "rows": 1,
        "order": [*windows, *(i for i in range(16) if i not in windows)],
    }
    gesture["tracks"] = {
        "clipProgress": [
            {"tMs": time(gesture, frame), "v": progress, "ease": "hold"}
            for frame, progress in ((94, 0.125), (98, 0.25), (103, 0.375), (109, 0.5), (115, 1.0))
        ]
    }
    reveal(gesture, ((94, (0, 0.12, 1, 0.76), "hold"), (115, FULL, "hold")))
    defocus(gesture, 115, 124, 28, 0)
    return [
        entry,
        gesture,
        foreground("trail_foreground", "trail_entrance", 0, 50, "people"),
        foreground("gesture_foreground", "forest_gesture", 94, 115),
    ]


def trek() -> list[dict[str, Any]]:
    hikers = take("climbing_the_trail", 141, 175, "people", "warm", "action", z=1)
    reveal(hikers, (
        (141, (0, 0.29, 1, 0.43), "hold"), (154, (0, 0, 1, 0.72), "hold"),
        (156, FULL, "hold"),
    ))  # fmt: skip
    defocus(hikers, 171, 175, 0, 26)
    summit = take("summit_view", 175, 184, "scenery", "cool", "establishing")
    cliff = take("cliff_path", 184, 221, "person", "cool", "establishing")
    sunlight = take("sunlit_path", 221, 250, "person", "dark", "action")
    portrait = take("trail_portrait", 239, 284, "people", "warm", "people", size="medium", z=2)
    reveal(portrait, ((239, (0.17, 0.19, 0.66, 0.62), "hold"), (250, FULL, "hold")))
    defocus(portrait, 250, 254, 21, 0)
    rest = take("rocky_rest_stop", 279, 335, "people", "warm", "establishing", z=3)
    reveal(rest, ((279, (0.215, 0.22, 0.57, 0.56), "hold"), (284, FULL, "hold")))
    defocus(rest, 284, 291, 22, 0)
    return [
        hikers,
        summit,
        cliff,
        sunlight,
        portrait,
        rest,
        foreground("climb_foreground", "climbing_the_trail", 141, 156, "people"),
        foreground("cliff_lead", "cliff_path", 179, 184),
        foreground("sunlight_lead", "sunlit_path", 206, 221),
        foreground("portrait_foreground", "trail_portrait", 239, 250),
        foreground("rest_lead", "rocky_rest_stop", 272, 284),
    ]


def closing() -> list[dict[str, Any]]:
    main = take("ridge_walk", 314, 431, "scenery", "cool", "closer", z=4)
    main["clip"] = {
        "shape": "polygon",
        "points": [[0.12, 0], [0.44, 0], [1, 0.875], [1, 1], [0.76, 1]],
    }
    main["tracks"] = {"clipProgress": [
        {"tMs": 0, "v": 0.9999, "ease": "hold"}, {"tMs": time(main, 336), "v": 1.0}
    ]}  # fmt: skip
    defocus(main, 336, 340, 24, 0)
    reveal(main, (
        (314, FULL, "hold"), (411, FULL, "linear"),
        (420, (0, 41 / 144, 1, 67 / 144), "linear"),
        (429, (0, 75 / 144, 1, 2 / 144), "linear"),
        (430, (0, 76 / 144, 1, 0.005), "hold"),
    ))  # fmt: skip
    out = [main, foreground("ridge_foreground", "ridge_walk", 316, 336)]
    for start, end, name, box in (
        (363, 407, "left_upper", (0.107, 0.0, 0.222, 0.5)),
        (366, 409, "right_upper", (0.673, 0.0, 0.213, 0.5)),
        (370, 408, "left_lower", (0.107, 0.5, 0.222, 0.5)),
        (375, 410, "right_lower", (0.673, 0.5, 0.213, 0.5)),
    ):
        tile = take(name, start, end, "person", "neutral", "detail", z=8, box=box)
        defocus(tile, start, start + 2, 10, 0)
        out.append(tile)
    return out


def template() -> dict[str, Any]:
    return {
        "schemaVersion": "1.1", "id": "travel_v26", "kind": "template",
        "meta": {"title": "The trail above the clouds", "durationMs": ms(END_FRAME), "fps": 30,
                 "width": 1914, "height": 1080, "styleFamily": "masked-trail-journal"},
        "background": {"type": "solid", "color": "#000000"},
        "provenance": {"createdBy": "hand"},
        "assets": [], "layers": [*opening(), *trek(), *closing()],
        "warnings": [
            {"code": "UNSUPPORTED_EFFECT", "layerId": "trail_entrance",
             "message": "The rising foreground is linked to the trail clip. The isolated sign "
                        "and exact hand-drawn contour are approximate."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "forest_gesture",
             "message": "The vertical openings sample one continuous video. The individual "
                        "strip contours and optical bokeh are approximated."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "ridge_walk",
             "message": "The closing panels and center-band collapse follow measured timing. "
                        "The original soft diagonal edges are approximated."},
        ],
        "music": {"assetId": None, "beatsMs": list(BEATS), "bpm": 110.09, "sections": [
            {"name": "Trail entrance", "startMs": 0},
            {"name": "Into the forest", "startMs": ms(94)},
            {"name": "Ridge above the trees", "startMs": ms(175)},
            {"name": "Mountain wrap-up", "startMs": ms(314)},
        ]},
    }  # fmt: skip


if __name__ == "__main__":
    document = template()
    apply_subject_boxes(document, "travel_v26")
    validate_project(document)
    output = Path(__file__).parents[1] / "travel_v26.json"
    output.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
