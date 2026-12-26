"""V15 flash montage, whip transitions and layered subject reveal, measured at 30 fps."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from subject_boxes import apply as apply_subject_boxes
from travel_v6 import title
from travel_v10 import ms, video

from copycut_schema import validate_project

END = 362
OPENING = (
    (0, "initial_sun", "extreme_wide", "scenery", "warm"),
    (4, "rocky_river", "wide", "scenery", "muted"),
    (8, "stone_building", "wide", "scenery", "dark"),
    (12, "green_road", "wide", "scenery", "warm"),
    (16, "sunset_statues", "wide", "object", "warm"),
    (20, "snow_range", "extreme_wide", "scenery", "cool"),
    (24, "distant_sunset", "extreme_wide", "scenery", "warm"),
    (28, "figure_at_rapids", "wide", "person", "cool"),
    (32, "layered_horizon", "extreme_wide", "scenery", "muted"),
    (36, "figure_on_ledge", "wide", "person", "dark"),
    (40, "woodland_clearance", "wide", "scenery", "cool"),
    (44, "figure_in_woods", "medium", "person", "warm"),
    (48, "flagged_landmark", "wide", "scenery", "muted"),
    (52, "hiker_below_ridge", "wide", "person", "cool"),
    (56, "walkers_by_road", "wide", "people", "neutral"),
    (60, "sun_on_horizon", "extreme_wide", "scenery", "warm"),
    (64, "forest_group", "wide", "people", "neutral"),
    (68, "interior_to_outside", "medium", "person", "dark"),
    (72, "flags_in_sun", "detail", "object", "warm"),
    (76, "evening_figure", "wide", "person", "warm"),
    (80, "sunlit_snowline", "extreme_wide", "scenery", "cool"),
    (84, "blue_hour_ridge", "extreme_wide", "scenery", "dark"),
)
SHOTS = (
    (90, 126, "traveler_by_flags", "medium", "person", "cool", "people"),
    (126, 165, "mist_over_forest", "wide", "scenery", "muted", "establishing"),
    (165, 190, "traveler_on_lane", "medium", "person", "warm", "action"),
    (190, 257, "view_from_fence", "wide", "person", "warm", "establishing"),
    (281, END, "mountain_walker_closer", "wide", "person", "warm", "closer"),
)
# What of each opening shot shows two frames ahead of its cut, over the shot before.
LEADS = {
    "rocky_river": "foreground", "stone_building": "object", "green_road": "foreground",
    "sunset_statues": "object", "snow_range": "foreground", "distant_sunset": "foreground",
    "figure_at_rapids": "person", "layered_horizon": "foreground", "figure_on_ledge": "person",
    "woodland_clearance": "foreground", "figure_in_woods": "person",
    "flagged_landmark": "object", "hiker_below_ridge": "person", "walkers_by_road": "people",
    "sun_on_horizon": "foreground", "forest_group": "people", "interior_to_outside": "person",
    "flags_in_sun": "foreground", "evening_figure": "person", "sunlit_snowline": "foreground",
    "blue_hour_ridge": "foreground",
}  # fmt: skip
PANEL_STARTS = (
    (232, "lodge_left", 0, "wide", "scenery", "bright"),
    (245, "woodland_hut_right", 2, "medium", "scenery", "warm"),
    (257, "river_center", 1, "wide", "scenery", "cool"),
)


def movement(start: int, *beats: tuple[int, float]) -> list[dict[str, Any]]:
    return [{"tMs": ms(frame) - ms(start), "v": value} for frame, value in beats]


def leads(
    opening: tuple[tuple[Any, ...], ...],
    kinds: dict[str, str],
    box: tuple[float, float, float, float] = (0, 0, 1, 1),
) -> list[dict[str, Any]]:
    """Each opening shot's foreground or subject, two frames ahead of its cut."""
    made = []
    for start, name, *_ in opening[1:]:
        lead = video(
            f"{name}_lead", start - 2, start, "medium", "scenery", "neutral", "transition", box
        )
        lead.update(zIndex=6, cutout={"subject": kinds[name], "continues": name})
        # the lead's first frame is still on the move
        lead["tracks"] = {"motionSmear": [
            {"tMs": 0, "v": 40, "ease": "hold"}, {"tMs": ms(start - 1) - ms(start - 2), "v": 0}
        ]}  # fmt: skip
        made.append(lead)
    return made


def template() -> dict[str, Any]:
    layers = [
        video(name, start, end, shot, subject, mood, "opener" if start == 0 else "transition")
        for (start, name, shot, subject, mood), end in zip(
            OPENING, [row[0] for row in OPENING[1:]] + [90], strict=True
        )
    ]
    layers.extend(leads(OPENING, LEADS))
    scenes = {
        name: video(name, start, end, shot, subject, mood, role)
        for start, end, name, shot, subject, mood, role in SHOTS
    }
    for name, (start, peak, cut, amount, angle) in (
        ("traveler_by_flags", (90, 119, 126, 78, 0)),
        ("mist_over_forest", (126, 160, 165, 100, 0)),
        ("traveler_on_lane", (165, 165, 172, 63, 0)),
    ):
        start_blur = max(start, peak - 7)
        blur = (
            [(start_blur, 0), (peak, amount), (cut, 0)]
            if start_blur < peak
            else [(peak, amount), (cut, 0)]
        )
        scenes[name]["tracks"] = {
            "motionSmear": movement(start, *blur),
            "smearAngle": [{"tMs": 0, "v": angle}],
        }
    scenes["mountain_walker_closer"]["slot"]["signature"]["notes"] = (
        "A single figure walking in an open landscape with the ridge visible. Keep the body and "
        "the place legible through the ending hold."
    )
    layers.extend(scenes.values())
    for start, name, col, shot, subject, mood in PANEL_STARTS:
        layer = video(name, start, 278, shot, subject, mood, "detail", (col / 3, 0, 1 / 3, 1))
        layer["zIndex"] = 2
        layers.append(layer)

    for start, end, anchor, white in (
        # the traveler's white shape shows twice: over the ridge two frames (gone again on
        # 88-89), then over their own shot
        (86, 88, "traveler_by_flags", True),
        (90, 95, "traveler_by_flags", True),
        (100, 110, "traveler_by_flags", False),
        # the fence viewer likewise: four frames over the lane (183-186), gone for three
        (183, 187, "view_from_fence", True),
        (190, 193, "view_from_fence", True),
        (270, 274, "mountain_walker_closer", True),
        (278, 281, "mountain_walker_closer", False),
    ):
        overlay = video(f"subject_{start}", start, end, "medium", "person", "neutral", "transition")
        overlay.update(zIndex=6, cutout={"subject": "person", "continues": anchor})
        if white:
            overlay["tracks"] = {"brightness": [{"tMs": 0, "v": 0}], "invert": [{"tMs": 0, "v": 1}]}
        layers.append(overlay)
    eyes = title("eyes", 100, 110, "EYES", "#A90E0C", 0.37, "Arial Black", 900, y=0.42)
    eyes["tracks"] = {"opacity": movement(100, (100, 0.15), (103, 1))}
    layers.append(eyes)
    # bright on the reference (box mean luma > 190): 230-231, 242-244, 254-256, 278-280
    for start, end, x, w in (
        (230, 232, 0, 1 / 3),
        (242, 245, 2 / 3, 1 / 3),
        (254, 257, 1 / 3, 1 / 3),
        (278, 281, 0, 1),
    ):
        layers.append({
            "id": f"light_{start}", "type": "shape", "startMs": ms(start), "endMs": ms(end),
            "zIndex": 5, "fill": {"kind": "solid", "color": "#FAF6DE"},
            "geometry": {"fit": "cover", "keyframes": [
                {"tMs": 0, "x": x, "y": 0, "w": w, "h": 1}
            ]},
        })  # fmt: skip
    return {
        "schemaVersion": "1.1", "id": "travel_v15", "kind": "template",
        "meta": {"title": "Mountain impressions", "durationMs": ms(END), "fps": 30,
                 "width": 1920, "height": 1080, "styleFamily": "subject-reveal-montage"},
        "background": {"type": "solid", "color": "#000000"},
        "provenance": {"createdBy": "hand"},
        "assets": [], "layers": layers,
        "warnings": [
            {"code": "UNSUPPORTED_EFFECT", "layerId": "traveler_by_flags",
             "message": "Motion smear represents the layered whip blur."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "subject_270",
             "message": "The silhouette flashes depend on clean mattes in replacement shots."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "rocky_river_lead",
             "message": "Each opening shot's lead is smeared by eye on its first frame."},
            {"code": "FONT_APPROXIMATED", "layerId": "eyes",
             "message": "The condensed red title is approximated."},
        ],
        "music": {"assetId": None, "beatsMs": []},
    }  # fmt: skip


if __name__ == "__main__":
    doc = template()
    apply_subject_boxes(doc, "travel_v15")
    validate_project(doc)
    output = Path(__file__).parents[1] / "travel_v15.json"
    output.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
