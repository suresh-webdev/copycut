"""Hand-measured V11 city walk, its lyric entrance and 21 subsequent hard cuts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from travel_v10 import ms, video

from copycut_schema import validate_project

END = 609
CUTS = (
    (0, "domed_square_opener", "wide", "scenery", "cool", "opener"),
    (149, "flowers_on_facade", "medium", "scenery", "warm", "detail"),
    (176, "baroque_statues", "wide", "scenery", "warm", "establishing"),
    (206, "formal_garden", "wide", "scenery", "saturated", "establishing"),
    (220, "stone_fountain", "wide", "scenery", "neutral", "establishing"),
    (234, "square_with_pedestrians", "wide", "people", "neutral", "establishing"),
    (247, "alley_exterior", "wide", "scenery", "muted", "transition"),
    (261, "carved_door", "detail", "object", "neutral", "detail"),
    (289, "sunlit_stone_wall", "wide", "scenery", "warm", "establishing"),
    (316, "stone_lane", "wide", "scenery", "neutral", "transition"),
    (329, "palm_canopy", "wide", "scenery", "warm", "detail"),
    (343, "plants_at_doorway", "medium", "scenery", "muted", "detail"),
    (356, "local_shopfront", "medium", "scenery", "warm", "detail"),
    (371, "street_transport", "wide", "vehicle", "muted", "action"),
    (400, "facade_against_sky", "wide", "scenery", "cool", "establishing"),
    (427, "street_under_awnings", "wide", "scenery", "saturated", "transition"),
    (442, "round_roof_against_sky", "wide", "scenery", "cool", "establishing"),
    (455, "flower_stand", "wide", "scenery", "saturated", "detail"),
    (469, "sailboat_masts", "wide", "scenery", "cool", "establishing"),
    (482, "flatbread_preparation", "detail", "food", "warm", "detail"),
    (510, "painted_interiors", "wide", "scenery", "saturated", "establishing"),
    (537, "market_lane_closer", "wide", "people", "saturated", "closer"),
)

WRITING = (
    # Positions moved by each word's ink-box centre on frame 120 vs the key's own render (sizes
    # already matched: "Can't" 202 px wide in both); every word had sat ~0.1 too low.
    (12, 16, "cant", "Can't", 0.4284, 0.3751),
    (21, 25, "take", "take", 0.6145, 0.3597),
    (30, 34, "my", "my", 0.3411, 0.5292),
    (39, 45, "eyes", "Eyes", 0.4836, 0.5125),
    (57, 62, "off", "off", 0.623, 0.5107),
    (95, 101, "you", "You", 0.5026, 0.6824),
)


def template() -> dict[str, Any]:
    layers = [
        video(name, start, end, shot, subject, mood, role)
        for (start, name, shot, subject, mood, role), end in zip(
            CUTS, [row[0] for row in CUTS[1:]] + [END], strict=True
        )
    ]
    layers[0]["slot"]["signature"]["notes"] = (
        "Wide view up through two facades to a bright landmark and open sky. The framing holds "
        "through the gradual lyric reveal."
    )
    layers[-1]["slot"]["signature"]["notes"] = (
        "A single forward or locked-off view into a local market with a subject crossing in depth."
    )
    for start, written, name, words, x, y in WRITING:
        layers.append({
            "id": f"lyric_{name}", "type": "text", "text": words, "editable": True, "zIndex": 10,
            "startMs": ms(start), "endMs": ms(149), "position": {"x": x, "y": y},
            "style": {"fontFamily": "Chalkboard SE", "sizeRel": 0.118, "weight": 400,
                      "color": "#F3F4E8", "align": "center", "letterSpacing": 0.045},
            "clip": {"shape": "rect", "dir": "left"},
            "tracks": {
                "clipProgress": [{"tMs": 0, "v": 0}, {"tMs": ms(written) - ms(start), "v": 1}],
                "rotate": [{"tMs": 0, "v": -4}],
            },
        })  # fmt: skip
    return {
        "schemaVersion": "1.1", "id": "travel_v11", "kind": "template",
        "meta": {"title": "City in small details", "durationMs": ms(END), "fps": 30,
                 "width": 1920, "height": 1080, "styleFamily": "handwritten-city-montage"},
        "background": {"type": "solid", "color": "#000000"},
        "provenance": {"createdBy": "hand"},
        "assets": [], "layers": layers,
        "warnings": [
            {"code": "FONT_APPROXIMATED", "layerId": "lyric_cant",
             "message": "A per-word reveal approximates the handwritten letter strokes."},
        ],
        "music": {"assetId": None, "beatsMs": []},
    }  # fmt: skip


if __name__ == "__main__":
    doc = template()
    validate_project(doc)
    output = Path(__file__).parents[1] / "travel_v11.json"
    output.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
