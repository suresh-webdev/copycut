"""V17 sideways landscape edit with measured strip, diagonal and subject match cuts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from travel_v10 import ms, video

from copycut_schema import validate_project

END = 432
OPENER = (
    (0, "snowfall", "dark"),
    (4, "clouds_near_summit", "cool"),
    (8, "snow_ridge", "cool"),
    (11, "mountain_garden", "saturated"),
    (14, "evening_ridge", "warm"),
    (17, "slope_and_trees", "cool"),
    (20, "upland_lake", "cool"),
    (23, "snow_viewpoint", "cool"),
)
MIDDLE = (
    (216, "dawn_fog", "warm"),
    (219, "sunlit_snow_ridge", "cool"),
    (223, "winter_woodland", "cool"),
    (226, "sunlit_forest", "warm"),
    (230, "wintry_viewpoint", "muted"),
    (232, "sheep_meadow", "saturated"),
    (235, "snowy_slope", "cool"),
    (237, "lake_from_rocks", "saturated"),
)
ENDING = (
    (376, "overcast_snowfield", "muted"),
    (379, "lit_clouds", "warm"),
    (383, "blue_sky_over_peak", "cool"),
    (386, "orange_evening_sky", "warm"),
    (389, "lake_and_snowy_range", "cool"),
    (393, "cloud_mass", "bright"),
    (397, "quiet_highland_lake", "cool"),
)
VERTICAL_PANELS = (
    (58, 0, "valley_path"),
    (62, 1, "road_in_snowfall"),
    (65, 2, "spring_foliage"),
    (69, 3, "frosted_tree"),
    (72, 4, "moody_snow"),
    (75, 5, "grazing_horse"),
    (78, 6, "winter_path"),
)
LATER_PANELS = (
    (84, 6, "road_and_sky"),
    (86, 5, "green_cascade"),
    (89, 4, "traveler_in_snow"),
    (91, 3, "framed_snow"),
    (94, 2, "hillside_animals"),
    (99, 1, "cold_rocky_stream"),
    (103, 0, "highway_through_hills"),
)
# Diagonal strips: each covers x = c + y for c in (c_lo, c_hi), frame-relative. Measured on the
# reference from the frame each pixel first changes along three rows (onset runs share a strip):
# the strips are wider than an even 0.238 and reach the bottom-left corner (c = -1), which the
# old even spacing left black.
DIAGONAL_SEQUENCES = (
    (
        163,
        (
            (110, "frost_on_hillside", 0.70, 1.0),
            (112, "green_sheep_pasture", 0.44, 0.70),
            (115, "calm_upland_water", 0.175, 0.44),
            (119, "snowy_pines", -0.177, 0.175),
            (123, "upland_horses", -0.46, -0.177),
            (126, "traveler_in_valley", -0.72, -0.46),
            (131, "sunny_meadow", -1.0, -0.72),
        ),
    ),
    (
        349,
        (
            (297, "sun_in_cloud", 0.70, 1.0),
            (300, "cold_sky", 0.46, 0.70),
            (303, "blue_lake", 0.145, 0.46),
            (306, "sunlit_trees", -0.17, 0.145),
            (309, "boats_in_motion", -0.485, -0.17),
            (312, "winter_hillside", -0.67, -0.485),
            (316, "woods_from_road", -1.0, -0.67),
        ),
    ),
)


def clockwise_box(box: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    x, y, w, h = box
    return round(1 - y - h, 6), x, h, w


def region(
    name: str,
    start: int,
    end: int,
    shot: str = "wide",
    subject: str = "scenery",
    mood: str = "cool",
    role: str = "establishing",
) -> dict[str, Any]:
    layer = video(name, start, end, shot, subject, mood, role)
    layer["geometry"]["sourceTurn"] = 90
    return layer


def window(
    layer: dict[str, Any],
    start: int,
    states: tuple[tuple[int, tuple[float, float, float, float]], ...],
) -> None:
    keys = []
    for frame, box in states:
        x, y, w, h = clockwise_box(box)
        keys.append({"tMs": ms(frame) - ms(start), "x": x, "y": y, "w": w, "h": h, "ease": "hold"})
    layer["mask"] = {"keyframes": keys}


def strip(layer: dict[str, Any], top: float, thickness: float, slope: float) -> None:
    polygon = [
        [1 - y, x]
        for x, y in ((0, top), (1, top + slope), (1, top + slope + thickness), (0, top + thickness))
    ]
    layer.update(
        clip={"shape": "polygon", "points": polygon},
        tracks={"clipProgress": [{"tMs": 0, "v": 0.9999}]},
    )


def template() -> dict[str, Any]:
    layers = []
    for scene, last in ((OPENER, 31), (MIDDLE, 243), (ENDING, 403)):
        for (start, name, mood), end in zip(
            scene, [row[0] for row in scene[1:]] + [last], strict=True
        ):
            role = "opener" if start == 0 else "transition"
            layers.append(region(name, start, end, mood=mood, role=role))
    for start, end, name, pose in (
        (0, 31, "looking_up", "Medium figure standing with face angled upward and arms relaxed."),
        (
            216,
            243,
            "back_view",
            "A full person shown from behind, framed low against the landscape.",
        ),
        (376, 403, "outstretched", "A full person stands with arms stretched out to each side."),
    ):
        anchor = region(f"{name}_source", start, end, "medium", "person", "neutral", "people")
        anchor["tracks"] = {"opacity": [{"tMs": 0, "v": 0}]}
        anchor["slot"]["signature"]["notes"] = pose
        anchor["slot"]["signature"]["pose"] = pose
        foreground = region(
            f"{name}_foreground", start, end, "medium", "person", "neutral", "people"
        )
        foreground.update(zIndex=10, cutout={"subject": "person", "continues": anchor["id"]})
        layers.extend([anchor, foreground])

    for start, end, row, name, subject in (
        (32, 57, 1, "snowy_center_panorama", "scenery"),
        (40, 57, 0, "upper_pasture", "animal"),
        (50, 57, 2, "lower_harbor", "scenery"),
        (137, 163, 0, "upper_sunset_clouds", "scenery"),
        (147, 163, 1, "center_snow_roofs", "scenery"),
        (155, 163, 2, "lower_frozen_lake", "scenery"),
    ):
        layer = region(name, start, end, subject=subject, role="transition")
        window(layer, start, ((start, (0, row / 3, 1, 1 / 3)),))
        layer["zIndex"] = 2
        layers.append(layer)
    switches = {col: start for start, col, _ in LATER_PANELS}
    for start, col, name in VERTICAL_PANELS + LATER_PANELS:
        layer = region(
            name, start, switches[col] if start < switches[col] else 110, role="transition"
        )
        window(layer, start, ((start, (col / 7, 0, 1 / 7, 1)),))
        layers.append(layer)
    for end, sequence in DIAGONAL_SEQUENCES:
        for start, name, c_lo, c_hi in sequence:
            layer = region(name, start, end, role="transition")
            strip(layer, 1 - c_hi, c_hi - c_lo + 0.004, -1.0)  # 0.004 overlap: no seam
            layers.append(layer)
    for i, (start, name) in enumerate(
        (
            (321, "mountain_crossbar"),
            (325, "bright_pasture_crossbar"),
            (330, "winter_crossbar"),
            (333, "evening_crossbar"),
            (339, "forest_crossbar"),
        )
    ):
        layer = region(name, start, 349, role="transition")
        layer["zIndex"] = 2
        strip(layer, 0.60 - i * 0.24, 0.24, 1.05)
        layers.append(layer)

    for start, end, name, reveal in (
        (
            163,
            210,
            "snow_ridge_strip_reveal",
            ((163, 1), (165, 2), (167, 3), (170, 4), (173, 5), (176, 6), (181, 7)),
        ),
        (197, 216, "pasture_strip_takeover", ((197, 1), (200, 2), (202, 3), (205, 5), (210, 7))),
        (
            262,
            292,
            "village_strip_close",
            ((262, 7), (269, 6), (271, 5), (274, 4), (277, 3.9), (280, 3), (283, 2), (287, 1)),
        ),
        (
            403,
            429,
            "tent_strip_close",
            (
                (403, 7),
                (406, 6),
                (408, 5),
                (411, 4.5),
                (415, 3.5),
                (417, 2.6),
                (421, 1.8),
                (425, 1),
            ),
        ),
    ):
        layer = region(name, start, end, role="closer" if start == 403 else "transition")
        x_right = name == "pasture_strip_takeover"
        window(
            layer,
            start,
            tuple(
                (frame, (1 - count / 7 if x_right else 0, 0, count / 7, 1))
                for frame, count in reveal
            ),
        )
        layer["zIndex"] = 1 if x_right else 0
        layers.append(layer)
    for start, end, name, height in (
        (243, 252, "boats_through_town", 1 / 3),
        (252, 262, "coast_through_canyon", 0.57),
        (349, 359, "forest_path_edges", 1 / 3),
        (359, 369, "snow_roofs_edges", 0.57),
        (369, 376, "deep_snow_path", 1),
    ):
        layer = region(name, start, end, role="transition")
        if start in (349, 359):
            layer["clip"] = {"shape": "tiles", "cols": 6, "rows": 1, "order": [0, 5, 1, 4, 2, 3]}
            tiles = 2 if start == 349 else 4
            layer["tracks"] = {"clipProgress": [{"tMs": 0, "v": (tiles - 0.5) / 6}]}
        else:
            window(layer, start, ((start, (0, (1 - height) / 2, 1, height)),))
        layers.append(layer)
    return {
        "schemaVersion": "1.1", "id": "travel_v17", "kind": "template",
        "meta": {"title": "Across the snowline", "durationMs": ms(END), "fps": 30,
                 "width": 1080, "height": 1920, "styleFamily": "sideways-multi-strip"},
        "background": {"type": "solid", "color": "#000000"},
        "provenance": {"createdBy": "hand"},
        "assets": [], "layers": layers,
        "warnings": [
            {"code": "UNSUPPORTED_EFFECT", "layerId": "looking_up_foreground",
             "message": "Foreground continuity depends on a clean subject matte and pose match."},
            {"code": "UNSUPPORTED_EFFECT", "layerId": "mountain_crossbar",
             "message": "Measured diagonal windows approximate the angles and band widths."},
        ],
        "music": {"assetId": None, "beatsMs": []},
    }  # fmt: skip


if __name__ == "__main__":
    doc = template()
    validate_project(doc)
    output = Path(__file__).parents[1] / "travel_v17.json"
    output.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
