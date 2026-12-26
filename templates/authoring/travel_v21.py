"""V21 held mountain sequence with matching subject prelaps and a tent-framed close."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from same_clip import apply as apply_same_clip
from subject_boxes import apply as apply_subject_boxes
from travel_v10 import ms, video

from copycut_schema import validate_project

END = 536
ROCK_STRIPS = ((350, 0.195), (357, 0.413), (363, 0.619), (369, 0.841), (376, 1))
SHOTS = (
    (0, 107, "traveler_with_goggles", "medium", "person", "cool", "opener"),
    (107, 146, "open_highland_background", "extreme_wide", "scenery", "cool", "establishing"),
    (146, 192, "figures_across_plateau", "wide", "people", "cool", "establishing"),
    (192, 237, "traveler_entering_dusk_ridge", "wide", "person", "dark", "action"),
    (237, 249, "peak_emerging_from_cloud", "wide", "scenery", "muted", "establishing"),
    (249, 311, "pair_at_misty_outlook", "medium", "people", "cool", "people"),
    (311, 376, "traveler_in_front_of_glowing_peak", "medium", "person", "dark", "people"),
    (350, 413, "isolated_rock_peak", "wide", "scenery", "neutral", "establishing"),
    (404, END, "tent_framed_outlook_closer", "wide", "people", "cool", "closer"),
)
NOTES = {
    "traveler_with_goggles": (
        "Centered medium shot of a traveler on a rocky overlook, ideally bringing both hands "
        "up to their face toward the end. Hold the position for the background change."
    ),
    "figures_across_plateau": (
        "People small in frame on an open ground plane. Different depths read clearly in one shot."
    ),
    "traveler_entering_dusk_ridge": "A whole traveler crosses the lower ridge in profile.",
    "pair_at_misty_outlook": "Two travelers face out toward layered scenery over real ground.",
    "tent_framed_outlook_closer": (
        "An outward view through a dark tent, doorway or window, with two people small beside a "
        "still body of water. Look for a sustained view and a clean central opening."
    ),
}


def template() -> dict[str, Any]:
    layers = []
    for start, end, name, shot, subject, mood, role in SHOTS:
        layer = video(name, start, end, shot, subject, mood, role)
        if name in NOTES:
            layer["slot"]["signature"]["notes"] = NOTES[name]
        if name in ("open_highland_background", "peak_emerging_from_cloud"):
            layer["tracks"] = {
                "invert": [
                    {"tMs": 0, "v": 1, "ease": "hold"},
                    {"tMs": ms(start + 1) - ms(start), "v": 0},
                ]
            }
        if name == "figures_across_plateau":
            layer["timeMap"] = [
                {"tMs": 0, "v": 0},
                {"tMs": layer["endMs"] - layer["startMs"], "v": 0},
            ]
        if name == "isolated_rock_peak":
            layer["zIndex"] = 2
            layer["mask"] = {
                "keyframes": [
                    {"tMs": ms(f) - ms(start), "x": 0, "y": 0, "w": width, "h": 1, "ease": "hold"}
                    for f, width in ROCK_STRIPS
                ]
            }
            layer["clip"] = {
                "shape": "polygon",
                "points": [
                    [0.203, 0],
                    [0.703, 0],
                    [0.744, 0.11],
                    [0.803, 0.33],
                    [0.825, 0.50],
                    [0.834, 0.72],
                    [0.819, 0.83],
                    [0.775, 1],
                    [0.216, 1],
                ],
            }
            layer["tracks"] = {
                "clipProgress": [
                    {"tMs": 0, "v": 1, "ease": "hold"},
                    {"tMs": ms(404) - ms(start), "v": 0.999},
                ]
            }
        if name == "tent_framed_outlook_closer":
            layer["tracks"] = {
                "opacity": [
                    {"tMs": ms(f) - ms(start), "v": opacity}
                    for f, opacity in ((404, 1), (478, 1), (507, 0.72), (525, 0.40), (536, 0.05))
                ]
            }
        layers.append(layer)

    for anchor, start, end, white, hold in (
        ("traveler_with_goggles", 0, 2, True, False),
        ("traveler_with_goggles", 107, 132, False, True),
        # The dusk traveler pops in as a white shape (210-211) on a ridge that was empty until
        # then; the empty ridge before it is not built (the shot shows its traveler from 192).
        ("traveler_entering_dusk_ridge", 210, 212, True, False),
        ("traveler_entering_dusk_ridge", 237, 249, False, False),
        ("pair_at_misty_outlook", 248, 249, True, False),
        ("pair_at_misty_outlook", 310, 311, False, False),
    ):
        overlay = video(f"subject_{start}", start, end, "medium", "person", "muted", "transition")
        overlay.update(zIndex=4, cutout={"subject": "person", "continues": anchor})
        if white:
            overlay["tracks"] = {"brightness": [{"tMs": 0, "v": 0}], "invert": [{"tMs": 0, "v": 1}]}
        if hold:
            overlay["timeMap"] = [
                {"tMs": 0, "v": 0},
                {"tMs": overlay["endMs"] - overlay["startMs"], "v": 0},
            ]
        layers.append(overlay)
    layers.append(
        {
            "id": "outlook_background_flash",
            "type": "shape",
            "zIndex": 3,
            "startMs": ms(310),
            "endMs": ms(311),
            "fill": {"kind": "solid", "color": "#FFFDF8"},
            # Keep picture detail under the cue when a traveler matte could not be made.
            "tracks": {"opacity": [{"tMs": 0, "v": 0.60}]},
        }
    )
    return {
        "schemaVersion": "1.1", "id": "travel_v21", "kind": "template",
        "meta": {"title": "A high camp", "durationMs": ms(END), "fps": 30,
                 "width": 1920, "height": 1080, "styleFamily": "held-mountain-continuity"},
        "background": {"type": "solid", "color": "#000000"},
        "provenance": {"createdBy": "hand"},
        "assets": [], "layers": layers,
        "warnings": [
            {"code": "UNSUPPORTED_EFFECT", "layerId": "figures_across_plateau",
             "message": ("The plateau holds one source frame. Five independently placed traveler "
                         "mattes require separate usable source views.")},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "isolated_rock_peak",
             "message": "The tent-opening outline uses a fixed polygon at the measured cut."},
        ],
        "music": {"assetId": None, "beatsMs": []},
    }  # fmt: skip


if __name__ == "__main__":
    doc = template()
    apply_subject_boxes(doc, "travel_v21")
    apply_same_clip(doc, "travel_v21")
    validate_project(doc)
    output = Path(__file__).parents[1] / "travel_v21.json"
    output.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
