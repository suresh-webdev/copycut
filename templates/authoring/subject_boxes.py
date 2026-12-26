"""Measured reference subject boxes for cut-outs (`cutout.subjectBox`, output-relative).

Measured 2026-11-24 with the footage matcher's own Florence-2 detector on each reference, one
frame after the cut-out starts (largest person box), then checked by eye on a contact sheet.
Left out: sideways sources (v12, v17), boxes not on the subject (v13 inset_subject_flash, v30
walker_negative on the handlebars, v32 concourse_silhouette over the crowd), frames with no
detection, and untyped object/foreground cut-outs (the detector boxes the background, not the
object). v24's typed leads (2026-11-25): boats and train from the detector restricted to the
anchor's type (vehicle; the train read as "boat" but boxed the train); pot, toast, plate and
the five untyped leads (stall, balloon, relief, lamppost, temple) by eye from the reference frames
on a 10% grid, as the rest of the hand key (the detector sees no food and boxes the background).
v32's food lead (2026-12-26) by eye on a 5% grid over reference frame 75.
v6's peak (2026-12-26) from the frames where only it is lit (2-3), its traveler by eye on
crops of frames 35-92, its sky traveler from the pixels that change between 284 and 285.
v13's night summits (2026-12-26) by eye on frames 129-131: the range fills the frame's width from
45% down; the white pre-reveal's box starts at 52%, where the ridge crosses THE (a box from 45%
claimed the whole word covered and the matcher refused its own reference as off the title).
A cut-out without a box has no size requirement.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

BOXES: dict[str, dict[str, dict[str, float]]] = json.loads(
    (Path(__file__).with_name("subject_boxes.json")).read_text("utf-8")
)


def apply(document: dict[str, Any], name: str) -> None:
    """Set each measured cut-out's `subjectBox` (in place)."""
    for layer in document["layers"]:
        box = BOXES.get(name, {}).get(layer["id"])
        if box is not None and "cutout" in layer:
            layer["cutout"]["subjectBox"] = dict(box)
