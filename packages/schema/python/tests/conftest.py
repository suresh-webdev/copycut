import json
from pathlib import Path
from typing import Any

import pytest

from copycut_schema import check_project

REPO = Path(__file__).resolve().parents[4]


@pytest.fixture
def project() -> dict[str, Any]:
    """The Himachal template filled from one long clip plus its matted (alpha) copy."""
    doc: dict[str, Any] = json.loads((REPO / "templates/himachal_v1.json").read_text())
    doc["kind"] = "project"
    doc["assets"] = [
        {"id": "clip", "kind": "video", "durationMs": 120_000},
        {"id": "clip_b", "kind": "video", "durationMs": 60_000},
        {"id": "song", "kind": "audio", "durationMs": 30_000},
        {
            "id": "clip_cut",
            "kind": "video",
            "durationMs": 120_000,
            "alpha": True,
            "derivedFrom": {"assetId": "clip", "offsetMs": 0},
        },
    ]
    regions = [la for la in doc["layers"] if la["type"] == "video_region"]
    by_slot = {la["slot"]["slotId"]: la for la in regions}
    cursor = 10_000
    for layer in (la for la in regions if "cutout" not in la):
        length = layer["endMs"] - layer["startMs"]
        layer["slot"]["source"] = {"assetId": "clip", "inMs": cursor, "outMs": cursor + length}
        cursor += length
    for layer in (la for la in regions if "cutout" in la):
        linked = by_slot.get(layer["cutout"].get("continues", ""))
        start = 0
        if linked:
            start = linked["slot"]["source"]["inMs"] + layer["startMs"] - linked["startMs"]
        length = layer["endMs"] - layer["startMs"]
        layer["slot"]["source"] = {"assetId": "clip_cut", "inMs": start, "outMs": start + length}
    assert check_project(doc) == []
    return doc
