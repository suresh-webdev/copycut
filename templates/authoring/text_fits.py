"""Measured size and position corrections for text layers (`sizeRel`, `position`).

Measured 2026-11-25: for each title in a saturated colour, the reference's ink box (colour mask
around the text's rows) against the key's own render of it. A correction is kept only where both
boxes have the same proportions (within 15%), so size and position explain the difference and
the font is not in question; merged or font-mismatched boxes are left for a person. Each
template's change was kept only if its reconstruction from the reference improved.

2026-11-26, v6: a `fontFamily` moves a word to the bundled Noto Serif Display Condensed, fitted
to the reference's ink WIDTH and centre (its lettering is stretched taller than any face; the
height still falls short by 1.5-2.6x on the big words, the small "Where"/"We" fit within 12%).
A `scaleY` (schema `style.scaleY`, approved 2026-11-26) then stretches the letters to the
reference ink height, and `y` is re-centred on a render with it.

2026-12-26, v6's six difference-blend words (MY, Minds, AWAKE, I, FEEL, SO): their colour is
the picture's negative, so no colour mask finds them. Their outlines stay put while the picture
moves: the edge strength each pixel keeps over the word's frames (10th percentile) is the
letters' outline, its extent the ink box. Size, `scaleY` and place set from two renders of the
words alone; every ink box within 1 px of the reference's.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

FITS: dict[str, dict[str, dict[str, Any]]] = json.loads(
    (Path(__file__).with_name("text_fits.json")).read_text("utf-8")
)


def apply(document: dict[str, Any], name: str) -> None:
    """Set each measured text layer's size and position (in place)."""
    for layer in document["layers"]:
        fit = FITS.get(name, {}).get(layer["id"])
        if fit is not None and layer["type"] == "text":
            layer["style"]["sizeRel"] = fit["sizeRel"]
            layer["position"] = {"x": fit["x"], "y": fit["y"]}
            if "fontFamily" in fit:  # a bundled face that fits better than the guessed one
                layer["style"]["fontFamily"] = fit["fontFamily"]
            if "scaleY" in fit:  # lettering stretched taller than the face draws it
                layer["style"]["scaleY"] = fit["scaleY"]
