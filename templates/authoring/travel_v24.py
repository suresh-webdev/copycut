"""V24 station-to-river loop, measured titles, wipes and incoming foregrounds."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from same_clip import apply as apply_same_clip
from subject_boxes import apply as apply_subject_boxes
from travel_v10 import ms, video

from copycut_schema import validate_project

END_FRAME = 353
# The first frames of each incoming background. The foreground often appears sooner.
SHOTS = (
    (0, "train_arrival", "wide", "vehicle", "dark", "opener"),
    (1, "station_steps", "wide", "people", "dark", "establishing"),
    (30, "station_platform", "wide", "scenery", "dark", "establishing"),
    (54, "old_town", "wide", "scenery", "warm", "establishing"),
    (75, "street_grill", "detail", "food", "warm", "detail"),
    (99, "toast_detail", "detail", "food", "warm", "detail"),
    (121, "food_stall", "medium", "object", "warm", "detail"),
    (141, "food_served", "detail", "food", "warm", "detail"),
    (162, "balloon_street", "wide", "object", "warm", "action"),
    (184, "horse_relief", "wide", "object", "warm", "detail"),
    (205, "river_overlook", "wide", "scenery", "muted", "establishing"),
    (227, "temple_ghat", "wide", "scenery", "warm", "establishing"),
    (248, "boats_at_ghat", "wide", "vehicle", "warm", "action"),
    (269, "river_crossing", "wide", "vehicle", "muted", "transition"),
    (284, "riverbank", "wide", "scenery", "muted", "establishing"),
    (303, "stone_ghat", "wide", "scenery", "warm", "establishing"),
    (331, "train_departure", "wide", "vehicle", "dark", "closer"),
)
WIPES = {
    1: (19, "down"),
    30: (39, "left"),
    54: (58, "center"),
    75: (78, "bottomRight"),
    284: (291, "down"),
    303: (311, "down"),
}
# Incoming food, craft and landmarks appear over the outgoing background,
# and remain isolated during a short smear as the incoming background resolves.
FOREGROUNDS = (
    ("pot_lead", "street_grill", 69, 78),
    ("toast_lead", "toast_detail", 89, 103),
    ("stall_lead", "food_stall", 110, 124),
    ("plate_lead", "food_served", 135, 144),
    ("balloon_lead", "balloon_street", 157, 166),
    ("relief_lead", "horse_relief", 178, 188),
    ("lamppost_lead", "river_overlook", 203, 207),
    ("temple_lead", "temple_ghat", 221, 230),
    ("boats_lead", "boats_at_ghat", 243, 250),
    ("train_lead", "train_departure", 325, 334),
)
BEATS = (
    424,
    1109,
    1805,
    2595,
    3303,
    4023,
    4719,
    5428,
    6124,
    6856,
    7552,
    8249,
    8957,
    9665,
    10362,
    11070,
)


# Measured on the reference (vertical edge energy per frame): the background is already smeared
# 2-3 frames BEFORE each of these cuts (gy 6-15 falls to 1-2), so the outgoing shot whips out as
# the incoming one whips in, and the leads float sharp over both.
TAIL = 3


def smear(start: int, at: int, end: int) -> dict[str, Any]:
    return {
        "motionSmear": [
            {"tMs": ms(at) - ms(start), "v": 0},
            {"tMs": ms(at + 1) - ms(start), "v": 44},
            {"tMs": ms(end) - ms(start), "v": 0},
        ],
        "smearAngle": [{"tMs": 0, "v": 90}],
    }


def template() -> dict[str, Any]:
    layers = []
    bounds = [shot[0] for shot in SHOTS[1:]] + [END_FRAME]
    by_start = {start: end for _, anchor, _, end in FOREGROUNDS
                for start, name, *_ in SHOTS if anchor == name}  # fmt: skip
    for index, ((start, name, scale, subject, mood, role), next_start) in enumerate(
        zip(SHOTS, bounds, strict=True)
    ):
        end = WIPES.get(next_start, (next_start, ""))[0]
        layer = video(name, start, end, scale, subject, mood, role)
        layer["zIndex"] = index
        if start in WIPES:
            last, direction = WIPES[start]
            layer["clip"] = {"shape": "rect", "dir": direction}
            layer["tracks"] = {"clipProgress": [
                {"tMs": 0, "v": 0.05}, {"tMs": ms(last) - ms(start), "v": 1}
            ]}  # fmt: skip
        elif start in by_start or start == 269:
            last = by_start.get(start, 272)
            layer["tracks"] = smear(start, start, last)
        if next_start in by_start or next_start == 269:  # whips out into that cut
            tracks = layer.setdefault("tracks", {})
            tracks.setdefault("motionSmear", []).extend(
                [
                    {"tMs": ms(end - TAIL) - ms(start), "v": 0},
                    {"tMs": ms(end - 1) - ms(start), "v": 44},
                ]
            )
            tracks["smearAngle"] = [{"tMs": 0, "v": 90}]
        layers.append(layer)
    for name, anchor, start, end in FOREGROUNDS:
        lead = video(name, start, end, "detail", "object", "warm", "transition")
        lead.update(zIndex=20, cutout={"subject": "foreground", "continues": anchor})
        layers.append(lead)
    layers.append({
        "id": "destination", "type": "text", "startMs": ms(22), "endMs": ms(56), "zIndex": 24,
        "text": "Banaras", "editable": True, "position": {"x": 0.495, "y": 0.4766},
        # The bundled heavy face, fitted to the reference's settled lettering (within 0.1%).
        "style": {"sizeRel": 0.2547, "weight": 900, "fontFamily": "Arial Black",
                  "color": "#F6EADA", "letterSpacing": -0.0425, "align": "center"},
        "animation": {"in": "fade_down", "durationMs": ms(17)},
    })  # fmt: skip
    return {
        "schemaVersion": "1.1", "id": "travel_v24", "kind": "template",
        "meta": {"title": "Banaras by rail and river", "durationMs": ms(END_FRAME), "fps": 30,
                 "width": 1920, "height": 1080, "styleFamily": "foreground-travel-loop"},
        "background": {"type": "solid", "color": "#000000"},
        "provenance": {"createdBy": "hand"},
        "assets": [], "layers": layers,
        "warnings": [
            {"code": "UNSUPPORTED_EFFECT", "layerId": "destination",
             "message": "The staggered individual title letters and their station occlusion are "
                        "approximated by an animated title."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "street_grill",
             "message": "Foregrounds are linked to their incoming sources. The original manual "
                        "mask contours and variable blur across the background are approximated."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "train_departure",
             "message": "The closing view recalls the arrival. Each source ranks independently."},
        ],
        "music": {"assetId": None, "beatsMs": list(BEATS), "bpm": 85.03, "sections": [
            {"name": "Night arrival", "startMs": 0},
            {"name": "Street and food", "startMs": ms(54)},
            {"name": "Ghats and river", "startMs": ms(205)},
            {"name": "Departure", "startMs": ms(331)},
        ]},
    }  # fmt: skip


if __name__ == "__main__":
    doc = template()
    apply_subject_boxes(doc, "travel_v24")
    apply_same_clip(doc, "travel_v24")
    validate_project(doc)
    output = Path(__file__).parents[1] / "travel_v24.json"
    output.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
