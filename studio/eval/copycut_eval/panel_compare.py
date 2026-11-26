"""Score matching independent video regions by timing and geometry.

Useful for grids and strips where a cut-only metric can match the right time to the wrong panel.
Animated masks and pixel effects need their own checks.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from .template_compare import _frame


def _panels(template: dict[str, Any], fps: int) -> Counter[tuple[Any, ...]]:
    def panel(layer: dict[str, Any]) -> tuple[Any, ...]:
        geometry = layer["geometry"]["keyframes"]
        path = tuple(
            (_frame(key["tMs"], fps), *(round(key[axis], 4) for axis in ("x", "y", "w", "h")))
            for key in geometry
        )
        return _frame(layer["startMs"], fps), _frame(layer["endMs"], fps), path

    return Counter(
        panel(layer)
        for layer in template["layers"]
        if layer["type"] == "video_region" and not layer.get("cutout") and not layer.get("matte")
    )


def compare_panels(key: dict[str, Any], auto: dict[str, Any]) -> dict[str, float | int]:
    """Exact frame bounds and normalized box keyframes, counting each panel once."""
    fps = key["meta"]["fps"]
    expected, found = _panels(key, fps), _panels(auto, fps)
    hit = (expected & found).total()
    true, predicted = expected.total(), found.total()
    return {
        "expected": true,
        "found": predicted,
        "matched": hit,
        "recall": hit / true if true else float(not predicted),
        "precision": hit / predicted if predicted else float(not true),
    }


FRAME_TOLERANCE = 1  # start and end within this many frames
MIN_IOU = 0.9  # first box overlap (intersection over union)


def _iou(a: dict[str, float], b: dict[str, float]) -> float:
    x0, y0 = max(a["x"], b["x"]), max(a["y"], b["y"])
    x1, y1 = min(a["x"] + a["w"], b["x"] + b["w"]), min(a["y"] + a["h"], b["y"] + b["h"])
    inter = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    union = a["w"] * a["h"] + b["w"] * b["h"] - inter
    return inter / union if union > 0 else 0.0


def _spans(template: dict[str, Any], fps: int) -> list[tuple[int, int, dict[str, float]]]:
    return [
        (_frame(la["startMs"], fps), _frame(la["endMs"], fps), la["geometry"]["keyframes"][0])
        for la in template["layers"]
        if la["type"] == "video_region" and not la.get("cutout") and not la.get("matte")
    ]


def match_panels(key: dict[str, Any], auto: dict[str, Any]) -> dict[str, float | int]:
    """One-to-one matching that tolerates measurement noise: a key region counts as found when
    an unused automatic one starts and ends within FRAME_TOLERANCE frames and its first box
    overlaps at MIN_IOU or more. `compare_panels` (exact bounds and boxes to 4 decimals) counted
    v14's correct regions as misses for a pixel of box difference (8/32 exact vs 12/32 here)."""
    fps = key["meta"]["fps"]
    expected, found = _spans(key, fps), _spans(auto, fps)
    used: set[int] = set()
    hit = 0
    for start, end, box in expected:
        best = None
        for i, (s, e, b) in enumerate(found):
            if i in used or abs(s - start) > FRAME_TOLERANCE or abs(e - end) > FRAME_TOLERANCE:
                continue
            overlap = _iou(box, b)
            if overlap >= MIN_IOU and (best is None or overlap > best[0]):
                best = (overlap, i)
        if best is not None:
            used.add(best[1])
            hit += 1
    true, predicted = len(expected), len(found)
    return {
        "expected": true,
        "found": predicted,
        "matched": hit,
        "recall": hit / true if true else float(not predicted),
        "precision": hit / predicted if predicted else float(not true),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--key", type=Path, required=True)
    parser.add_argument("--auto", type=Path, required=True)
    args = parser.parse_args()
    key, auto = (json.loads(path.read_text("utf-8")) for path in (args.key, args.auto))
    print(
        json.dumps(
            {"exact": compare_panels(key, auto), "tolerant": match_panels(key, auto)}, indent=2
        )
    )


if __name__ == "__main__":
    main()
