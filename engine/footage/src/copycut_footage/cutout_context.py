"""Use grounded footage descriptions to assess linked foregrounds and setting."""

from __future__ import annotations

import re
from typing import Any

from .describe import Box, Description
from .fit import Labels, in_window, subjects_of

_PLACE_PATTERNS = {
    "raised": (
        r"\b(?:on|from|at) (?:the )?(?:top of (?:a|the) (?:building|skyscraper|tower)"
        r"|(?:an? )?(?:rooftop|observation deck))\b"
    ),
    "trail": (
        r"\b(?:walking|hiking|running|standing) (?:down|along|on|through) "
        r"(?:a |the )?(?:(?:forest|bamboo|wooded) )?(?:path|trail)\b"
    ),
    "street": r"\b(?:on|down|along|across) (?:a |the )?(?:street|crosswalk|sidewalk|pavement)\b",
    "river": r"\b(?:view of|bridge (?:over|across)) (?:a |the )?(?:river|waterfall|ocean|sea)\b",
    "landscape": r"\b(?:mountains|hills|valley|foothills)\b",
}
_PLACE_CLASHES = {
    frozenset(pair) for pair in (("raised", "street"), ("raised", "landscape"), ("trail", "river"))
}


def _scene_place(samples: list[Description], start: int, end: int) -> str | None:
    captions = [d.caption.lower() for d in in_window(samples, start, end)
                if start - 800 <= d.t_ms <= end + 800]  # fmt: skip
    places = {next((place for place, words in _PLACE_PATTERNS.items() if re.search(words, c)), None)
              for c in captions}  # fmt: skip
    return next(iter(places)) if len(places) == 1 else None


def context_mismatch(
    project: dict[str, Any], child: dict[str, Any], anchor: dict[str, Any],
    descriptions: dict[str, list[Description]], start: int, end: int,
) -> bool:  # fmt: skip
    """Check realistic foreground over an unrelated plate before spending time on the matte."""
    a, b = child["startMs"], child["endMs"]
    if anchor["startMs"] < b and a < anchor["endMs"]:
        return False  # same-source layering such as text behind a traveler
    if any(all(k["v"] == v for k in keys)
           for name, v in (("brightness", 0), ("invert", 1))
           if (keys := child.get("tracks", {}).get(name))):  # fmt: skip
        return False  # an intentionally coloured silhouette or negative
    plates = [la for la in project["layers"] if la["type"] == "video_region"
              and not la.get("cutout") and la["startMs"] < b and a < la["endMs"]
              and la.get("zIndex", 0) < child.get("zIndex", 0)]  # fmt: skip
    plate = max(reversed(plates), key=lambda la: la.get("zIndex", 0), default=None)
    if plate is None or plate["startMs"] > a or plate["endMs"] < b or plate.get("timeMap"):
        return False
    boxes = [child.get("geometry", {}).get("keyframes", []), plate["geometry"]["keyframes"]]
    rects = {tuple(k[c] for c in "xywh") for keys in boxes for k in keys}
    if not all(boxes) or len(rects) != 1 or plate.get("mask") or plate.get("blend"):
        return False
    keys = plate.get("tracks", {}).get("clipProgress", []) if plate.get("clip") else []
    last_closed = max((k["tMs"] for k in keys if k["v"] < 1), default=-1)
    open_at = next((k["tMs"] for k in keys if k["tMs"] > last_closed), 0)
    if keys and (keys[-1]["v"] < 1 or a - plate["startMs"] < open_at):
        return False
    source, background = anchor["slot"]["source"], plate["slot"]["source"]
    if background is None or source["assetId"] == background["assetId"]:
        return False
    offset = background["inMs"] - plate["startMs"]
    fg = _scene_place(descriptions.get(source["assetId"], []), start, end)
    bg = _scene_place(descriptions.get(background["assetId"], []), a + offset, b + offset)
    return frozenset((fg, bg)) in _PLACE_CLASHES


_SUBJECT_LABELS = {
    "food": frozenset(
        {
            "food",
            "meal",
            "fruit",
            "vegetable",
            "bread",
            "rice",
            "noodles",
            "dessert",
            "dumpling",
            "dumplings",
            "cake",
            "sandwich",
            "soup",
        }
    ),
    "vehicle": frozenset(
        {
            "car",
            "cars",
            "automobile",
            "truck",
            "bus",
            "train",
            "locomotive",
            "tram",
            "boat",
            "boats",
            "ship",
            "ferry",
            "motorcycle",
            "bike",
            "scooter",
            "airplane",
            "bicycle",
            "jeep",
            "van",
            "helicopter",
        }
    ),
}


def foreground_boxes(
    desc: Description, kind: str, anchor_subject: str | None, labels: Labels
) -> list[Box]:
    """When a typed object anchors a generic matte, use grounded boxes of that class."""
    candidates = subjects_of(desc, kind, labels, labels.separable_area)
    required = _SUBJECT_LABELS.get(anchor_subject or "") if kind in ("object", "any") else None
    if not required:
        return candidates
    return [
        box
        for box in candidates
        if required.intersection(re.findall(r"[a-z]+", box.label.lower())[-1:])
    ]
