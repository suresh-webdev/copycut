"""Shots a reference took from one clip (`slot.sameClipAs`): a return to it or another cut in it.

Labelled by eye on the reference, shot beside shot; look-alike scenes from different clips are
not listed. Each entry names the group's FIRST shot, so the matcher fills the group from one of
the user's clips.
"""

from __future__ import annotations

from typing import Any

SAME_CLIP: dict[str, dict[str, str]] = {
    "travel_v6": {"valley_reprise": "valley_opener"},
    "travel_v7": {
        **{f"intro_window_{i}": "intro_window_0" for i in (1, 2, 3)},
        **{f"snow_window_{i}": "snow_window_1" for i in (0, 2, 3, 4, 5, 6)},
        **{f"inset_window_{i}": "inset_window_0" for i in (1, 2)},
        **{f"closing_window_{i}": "closing_window_0" for i in range(1, 8)},
        **{f"closing_meadow_{i}": "closing_meadow" for i in range(2, 6)},
    },
    "travel_v8": {
        "night_ridge_window": "night_mountain_ridge",
        "valley_return": "road_in_valley",
        "valley_return_2": "road_in_valley",
        "ridge_flick_2": "ridge_flick_1",
    },
    "travel_v9": {"city_at_night": "city_tile_9"},
    "travel_v10": {
        "sunset_return": "sunset",
        "birds_return": "birds",
        "water_pov_return": "water_pov",
    },
    "travel_v12": {"rain_road_wide_2": "rain_road_wide"},
    "travel_v13": {"motorcycle_perspective": "motorcycle_glance"},
    "travel_v16": {"palms_at_the_beach": "palms_preview"},
    "travel_v18": {
        "ornate_sanctuary": "temple_interior",
        "meadow_above_valley": "pasture_and_snowline",
    },
    "travel_v19": {
        "tall_pines_second_height": "tall_pines_first_height",
        "tall_pines_third_height": "tall_pines_first_height",
        "tall_pines_last_height": "tall_pines_first_height",
    },
    "travel_v21": {
        "figures_across_plateau": "open_highland_background",
        "pair_at_misty_outlook": "peak_emerging_from_cloud",
    },
    "travel_v23": {"departure_return_source": "departure"},
    "travel_v24": {"train_departure": "train_arrival"},
    "travel_v25": {
        "night_flight": "flight_approach",
        "flight_return": "flight_approach",
        "window_pan": "terminal_pan",
        "lights_pan": "terminal_pan",
        "pack_adjustment": "rest_stop",
    },
    "travel_v27": {
        "road_reprise": "opening_drive",
        "snow_ridge_past_trees": "snow_ridge",
        "snow_pass": "mountain_through_glass",
        "forest_return": "mountains_and_forest",
        "running_water": "woodland_creek",
        "meadow_closer": "golden_meadow",
    },
    "travel_v29": {"bird_strip": "bird_detail", "town_overhead": "town_overview"},
    "travel_v30": {"green_mountain_profile": "clouded_ridge_glimpse"},
    "travel_v31": {"footfalls_at_the_break": "waterline_footstep"},
    "travel_v32": {
        f"drink_{beat}_beat": "sharing_a_drink" for beat in ("second", "third", "fourth")
    },
}


def apply(document: dict[str, Any], name: str) -> None:
    """Link each listed shot to the first shot of its clip (in place)."""
    links = dict(SAME_CLIP[name])
    for layer in document["layers"]:
        if layer["type"] == "video_region" and "cutout" not in layer:
            first = links.pop(layer["slot"]["slotId"], None)
            if first is not None:
                layer["slot"]["sameClipAs"] = first
    if links:
        raise ValueError(f"{name}: no such shots {sorted(links)}")
