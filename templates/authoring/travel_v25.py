"""V25 Annapurna trip, measured two-frame intro, title and trail montage at 25 fps."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from same_clip import apply as apply_same_clip
from travel_v10 import video

from copycut_schema import validate_project

FPS = 25
END_FRAME = 307
BAND = (0.0, 86 / 720, 1.0, (634 - 86) / 720)
# The dog shot's iris: a circle of radius 340 px (of 960x720) centred at (480, 371), measured
# from its row widths on frame 224; the band cuts off its top and bottom.
IRIS = (140 / 960, 31 / 720, 680 / 960, 680 / 720)
SHOTS = (
    (0, "sunrise_peak", "wide", "scenery", "cool", "opener"),
    (4, "flight_approach", "wide", "vehicle", "dark", "transition"),
    (6, "terminal_traveler", "medium", "person", "cool", "people"),
    (8, "terminal_pan", "wide", "scenery", "dark", "transition"),
    (10, "dashboard_detail", "detail", "object", "muted", "detail"),
    (12, "hands_over_valley", "detail", "people", "cool", "detail"),
    (16, "night_flight", "wide", "vehicle", "dark", "transition"),
    (18, "morning_steps", "wide", "person", "muted", "action"),
    (20, "window_pan", "wide", "scenery", "dark", "transition"),
    (22, "laneway_hiker", "medium", "person", "bright", "people"),
    (24, "mountain_preview", "wide", "scenery", "cool", "establishing"),
    (28, "wing_detail", "wide", "vehicle", "dark", "transition"),
    (30, "group_hike", "medium", "people", "warm", "action"),
    (32, "lights_pan", "wide", "scenery", "dark", "transition"),
    (34, "mountain_twilight", "wide", "scenery", "dark", "establishing"),
    (36, "shrine_detail", "wide", "scenery", "bright", "detail"),
    (40, "flight_return", "wide", "vehicle", "dark", "transition"),
    (42, "boot_detail", "detail", "people", "muted", "detail"),
    (45, "night_lights", "wide", "scenery", "dark", "transition"),
    (52, "lodge_walk", "medium", "person", "cool", "people"),
    (123, "snow_hiker", "medium", "person", "bright", "action"),
    (135, "trekking_profile", "medium", "person", "bright", "people"),
    (140, "helicopter_ridge", "wide", "vehicle", "bright", "action"),
    (146, "snow_lodge", "wide", "scenery", "cool", "establishing"),
    (156, "rest_stop", "medium", "person", "warm", "people"),
    (162, "pack_adjustment", "medium", "person", "warm", "detail"),
    (170, "snow_trail", "medium", "person", "cool", "people"),
    (186, "base_camp", "wide", "people", "cool", "establishing"),
    (195, "tea_break", "medium", "person", "warm", "detail"),
    (201, "stone_gateway", "wide", "scenery", "cool", "establishing"),
    (207, "cloudy_valley", "wide", "scenery", "muted", "establishing"),
    (220, "dog_near_trail", "close", "animal", "warm", "detail"),
    (230, "golden_ridge", "wide", "people", "warm", "establishing"),
    (247, "snow_field", "wide", "scenery", "bright", "establishing"),
    (261, "lodge_meal", "detail", "food", "warm", "detail"),
    (269, "lodge_portrait", "close", "person", "cool", "people"),
    (281, "writing_notes", "detail", "object", "dark", "detail"),
    (285, "prayer_wheels", "medium", "person", "muted", "action"),
    (293, "final_valley", "wide", "scenery", "cool", "establishing"),
    (296, "last_lookout", "wide", "person", "dark", "closer"),
)
BURNS = (2, 14, 26, 38, 44, 97, 138, 200, 229, 246, 268, 292)
SCANS = {121: 2, 139: 1, 168: 2, 184: 2, 199: 1, 228: 1, 245: 1, 267: 1, 291: 1}
BEATS = (
    29,
    679,
    1283,
    1910,
    2444,
    3059,
    3675,
    4290,
    4917,
    5521,
    6124,
    6763,
    7390,
    7970,
    8597,
    9213,
    9839,
    10455,
    11059,
    11651,
)


def ms(frame: int) -> int:
    return frame * 40


def field(
    name: str, start: int, end: int, scale: str, subject: str, mood: str, role: str
) -> dict[str, Any]:
    box = IRIS if start == 220 else BAND
    layer = video(name, start, end, scale, subject, mood, role, box)
    layer.update(startMs=ms(start), endMs=ms(end))
    layer["slot"]["signature"]["minContinuousMs"] = ms(end - start)
    return layer


def burn(start: int) -> dict[str, Any]:
    x, y, w, h = BAND
    long = start < 44
    return {
        "id": f"burn_{start}", "type": "shape", "startMs": ms(start),
        "endMs": ms(start + (2 if long else 1)), "zIndex": 20,
        "geometry": {"keyframes": [{"tMs": 0, "x": x, "y": y, "w": w, "h": h}]},
        "fill": {"kind": "gradient", "colors": ["#FFF9CC", "#FFDEA3", "#CC7235"], "angle": 22},
        "tracks": {
            "opacity": [{"tMs": 0, "v": 0.92},
                        {"tMs": ms(1), "v": 0.72 if long else 0.35}],
            "brightness": [{"tMs": 0, "v": 1.4}, {"tMs": ms(1), "v": 0.66}],
        },
    }  # fmt: skip


def words(
    identifier: str, text: str, x: float, y: float, size: float, main: bool
) -> dict[str, Any]:
    return {
        "id": identifier, "type": "text", "text": text, "editable": True, "zIndex": 15,
        "startMs": ms(97), "endMs": ms(121), "position": {"x": x, "y": y},
        # The title's ink is 1.76x as wide as tall (0.778 x 0.59 of the frame), stretched beyond
        # any font: the narrowest bundled face (League Gothic at 75% width) matches its width and
        # centre and stays legible (tighter spacing or a faked bold merged the letters); its
        # height is 0.39, the rest needs a vertical stretch the schema does not have.
        "style": {"fontFamily": "League Gothic Condensed" if main else "Arial", "sizeRel": size,
                  "color": "#F00000" if main else "#FAF5EA", "weight": 400 if main else 900,
                  "letterSpacing": -0.03 if main else 0.0, "align": "center"},
    }  # fmt: skip


def template() -> dict[str, Any]:
    layers = []
    bounds = [item[0] for item in SHOTS[1:]] + [END_FRAME]
    for (start, name, scale, subject, mood, role), end in zip(SHOTS, bounds, strict=True):
        end = min((frame for frame in (2, 14, 26, 38, 44) if start < frame < end), default=end)
        layer = field(name, start, end, scale, subject, mood, role)
        tracks: dict[str, list[dict[str, Any]]] = {}
        scans = [(frame - start, length) for frame, length in SCANS.items() if start <= frame < end]
        if scans:
            tracks["grayscale"] = [{"tMs": 0, "v": 0}]
            tracks["contrast"] = [{"tMs": 0, "v": 1}]
            tracks["motionSmear"] = [{"tMs": 0, "v": 0}]
            for at, length in scans:
                for name, level, normal in (
                    ("grayscale", 1, 0),
                    ("contrast", 2.3, 1),
                    ("motionSmear", 55, 0),
                ):
                    tracks[name].extend([
                        {"tMs": ms(at - 1), "v": normal, "ease": "hold"},
                        {"tMs": ms(at), "v": level, "ease": "hold"},
                        {"tMs": ms(at + length), "v": normal},
                    ])  # fmt: skip
        if start in (8, 20, 32, 45):
            tracks["motionSmear"] = [{"tMs": 0, "v": 72}]
        if start == 207:
            tracks["invert"] = [
                {"tMs": 0, "v": 0, "ease": "hold"},
                {"tMs": ms(10), "v": 1, "ease": "hold"},
                {"tMs": ms(11), "v": 0},
            ]
        if tracks:
            layer["tracks"] = tracks
        if start == 220:
            layer.update(clip={"shape": "ellipse"})
            x, y, w, h = BAND
            layer["mask"] = {"keyframes": [{"tMs": 0, "x": x, "y": y, "w": w, "h": h}]}
            layer.setdefault("tracks", {})["clipProgress"] = [{"tMs": 0, "v": 0.9999}]
        layers.append(layer)
    layers.extend(burn(frame) for frame in BURNS)
    layers.extend([
        # fitted on a render: ink x 0.110-0.881 y 0.353-0.739 (reference 0.110-0.889 0.250-0.840)
        words("destination", "ANNAPURNA", 0.49, 0.545, 0.52, True),
        # ink boxes on frame 110 vs the key's own render: cap height 31 px of 720 (ours 35 at
        # 0.067), widths 84/86 px fit untracked Arial Black; centres x 179.5, 479.5, 791.5, y 151
        words("heading_the", "THE", 0.187, 0.211, 0.0594, False),
        words("heading_art", "ART", 0.4995, 0.211, 0.0594, False),
        words("heading_of", "OF", 0.8245, 0.211, 0.0594, False),
    ])  # fmt: skip
    return {
        "schemaVersion": "1.1", "id": "travel_v25", "kind": "template",
        "meta": {"title": "The art of Annapurna", "durationMs": ms(END_FRAME), "fps": FPS,
                 "width": 1440, "height": 1080, "styleFamily": "alpine-flash-montage"},
        "background": {"type": "solid", "color": "#000000"},
        "provenance": {"createdBy": "hand"},
        "assets": [], "layers": layers,
        "warnings": [
            {"code": "FONT_APPROXIMATED", "layerId": "destination",
             "message": "The tall condensed title uses an approximate typeface."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "burn_2",
             "message": "The two-frame leader, dense scanline distortion and light leaks use "
                        "gradient flashes and monochrome directional smear."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "dog_near_trail",
             "message": "The circular framing is measured. The fisheye warping is approximate."},
        ],
        "music": {"assetId": None, "beatsMs": list(BEATS), "bpm": 96.65, "sections": [
            {"name": "Travel flashes", "startMs": 0}, {"name": "Lodge approach", "startMs": ms(52)},
            {"name": "The ascent", "startMs": ms(123)},
            {"name": "Leaving the mountains", "startMs": ms(269)},
        ]},
    }  # fmt: skip


if __name__ == "__main__":
    doc = template()
    apply_same_clip(doc, "travel_v25")
    validate_project(doc)
    output = Path(__file__).parents[1] / "travel_v25.json"
    output.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
