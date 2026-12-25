"""V30 ultrawide rainy ride with staggered type, glitch cuts and a dark close."""

from __future__ import annotations

import json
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
    (107, 112, "rain_swollen_stream", "wide", "scenery", "cool", "transition"),
    (112, 118, "traveler_by_river", "medium", "person", "cool", "people"),
    (118, 124, "feet_on_rain_path", "detail", "person", "saturated", "detail"),
    (124, 149, "cliffside_steps", "wide", "person", "cool", "action"),
    (149, 172, "road_traffic_from_scooter", "wide", "vehicle", "cool", "action"),
    (170, 196, "open_field_in_fog", "wide", "scenery", "muted", "establishing"),
    (196, 222, "passenger_ride_in_rain", "wide", "person", "cool", "action"),
    (219, 243, "roadside_bus", "wide", "vehicle", "saturated", "action"),
    (240, 265, "roadside_landmark", "wide", "object", "cool", "detail"),
    (265, 290, "green_mountain_profile", "extreme_wide", "scenery", "cool", "establishing"),
    (287, 314, "friends_at_green_overlook", "wide", "people", "cool", "people"),
    (314, 337, "map_in_hand", "detail", "object", "warm", "detail"),
    (335, 359, "bird_over_ridge", "wide", "animal", "muted", "transition"),
    (359, 384, "night_bus_closer", "wide", "vehicle", "warm", "closer"),
)
GLITCHES = {
    # The transition texture is layered on the entering slot's own moving footage.
    "cliffside_steps": (3, 0.9),
    "open_field_in_fog": (5, 0.8),
    "roadside_bus": (5, 1),
    "roadside_landmark": (7, 0.9),
    "green_mountain_profile": (5, 0.9),
    "bird_over_ridge": (4, 0.75),
}


def track(start: int, *points: tuple[int, float]) -> list[dict[str, Any]]:
    return [{"tMs": ms(frame) - ms(start), "v": value} for frame, value in points]


def template() -> dict[str, Any]:
    layers = []
    for depth, (start, end, name, shot, subject, mood, role) in enumerate(SHOTS):
        layer = video(name, start, end, shot, subject, mood, role)
        layer["zIndex"] = depth
        if name in GLITCHES:
            frames, amount = GLITCHES[name]
            layer["slices"] = {"count": 14, "seed": start}
            layer["tracks"] = {
                "sliceAmount": track(start, (start, amount), (start + frames, 0)),
                "motionSmear": track(start, (start, 82), (start + frames + 1, 0)),
                "brightness": track(start, (start, 1.25), (start + frames, 1)),
            }
        if name in ("rain_swollen_stream", "road_traffic_from_scooter", "passenger_ride_in_rain"):
            layer["tracks"] = {"radialSmear": track(start, (start, 0.91), (start + 4, 0))}
        if name == "friends_at_green_overlook":
            layer["tracks"] = {
                "motionSmear": track(start, (start, 96), (start + 5, 0)),
                "smearAngle": [{"tMs": 0, "v": 90}],
            }
        if name == "bird_over_ridge":
            layer["mask"] = {"keyframes": [{"tMs": 0, "x": 0, "y": 0.12, "w": 1, "h": 0.76}]}
        if name == "night_bus_closer":
            layer["tracks"] = {
                "motionSmear": track(start, (359, 93), (364, 0)),
                "opacity": track(start, (359, 1), (379, 1), (384, 0)),
            }
        layers.append(layer)

    for i, (char, begin) in enumerate(zip("RANDOM", (9, 10, 13, 6, 3, 16), strict=True)):
        letter = title(
            f"main_letter_{i}",
            begin,
            75,
            char,
            "#F2F1ED",
            0.19,
            "Arial Black",
            900,
            x=0.307 + i * 0.078,
            y=0.369,
        )
        letter["zIndex"] = 25
        letter["tracks"] = {
            "opacity": track(begin, (begin, 0.22), (begin + 2, 0.95), (22, 0.56), (27, 1))
        }
        layers.append(letter)
    handwritten = title(
        "day", 13, 76, "day", "#FFD35D", 0.154, "Snell Roundhand", 700, x=0.29, y=0.257
    )
    handwritten["zIndex"] = 25
    handwritten["clip"] = {"shape": "rect", "dir": "left"}
    handwritten["tracks"] = {"clipProgress": track(13, (13, 0.3), (25, 0.75), (29, 1))}
    layers.append(handwritten)
    for name, start, end, x, y in (
        ("camera_rate_opener", 0, 76, 0.911, 0.061),
        ("camera_rate_detail", 314, 335, 0.074, 0.952),
    ):
        rate = title(name, start, end, "30 FPS", "#E5E5D8", 0.037, "Arial", 600, x=x, y=y)
        rate["zIndex"] = 25
        layers.append(rate)
    silhouette = video("walker_negative", 75, 76, "wide", "person", "cool", "transition")
    silhouette.update(zIndex=26, cutout={"subject": "person", "continues": "walker_into_mist"})
    silhouette["tracks"] = {"invert": [{"tMs": 0, "v": 1}]}
    credit = title("end_credit", 386, 423, "AE.VIVEKX", "#F5F1EB", 0.060, "Arial", 900)
    credit.update(zIndex=25, tracks={"opacity": track(386, (386, 0.5), (388, 1), (422, 1))})
    # A white flash hides the cut into the bird's wavy band; found by the analyzer's flash sweep,
    # opacity per frame measured against the settled picture (0.98, 0.45, 0.24, 0.12, 0.04).
    flash = {
        "id": "flash_337", "type": "shape", "startMs": ms(337), "endMs": ms(342), "zIndex": 30,
        "fill": {"kind": "solid", "color": "#FFF7E8"},
        "tracks": {"opacity": [
            {"tMs": ms(337 + k) - ms(337), "v": v, "ease": "hold"}
            for k, v in enumerate((0.98, 0.45, 0.24, 0.12, 0.04))
        ]},
    }  # fmt: skip
    layers.extend([silhouette, credit, flash])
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
            {"code": "UNSUPPORTED_EFFECT", "layerId": "roadside_bus",
             "message": "Deterministic slices approximate the source's layered glitch textures."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "bird_over_ridge",
             "message": "A rectangle stands in for the source's subtly curved window edges."},
        ],
        "music": {"assetId": None, "beatsMs": []},
    }  # fmt: skip


if __name__ == "__main__":
    doc = template()
    apply_same_clip(doc, "travel_v30")
    validate_project(doc)
    output = Path(__file__).parents[1] / "travel_v30.json"
    output.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
