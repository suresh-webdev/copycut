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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--key", type=Path, required=True)
    parser.add_argument("--auto", type=Path, required=True)
    args = parser.parse_args()
    key, auto = (json.loads(path.read_text("utf-8")) for path in (args.key, args.auto))
    print(json.dumps(compare_panels(key, auto), indent=2))


if __name__ == "__main__":
    main()
