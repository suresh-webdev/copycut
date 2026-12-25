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
    ("code", 359, 384, "csn", WHITE, 0.039, 700, 0.118, 0.117),
    ("way_home", 359, 384, "back to home", "#F2C6A4", 0.039, 700, 0.4985, 0.932),
)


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
            {"code": "UNSUPPORTED_EFFECT", "layerId": "weather",
             "message": "The small cloud icon beside the caption is not drawn."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "friends_at_green_overlook",
             "message": "The camera viewfinder marks over this shot are not drawn."},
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
