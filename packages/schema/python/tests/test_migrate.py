"""1.0 → 1.1 (ADR 0003): per-type edits become presets and blocks. Renders were compared frame
by frame on real footage: identical except the flash (per-ms vs per-frame ramp, 45 dB) and grid
lines during a fade (the lines are their own layer now, 42-50 dB on the line pixels)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from copycut_schema import check_project
from copycut_schema.migrate import migrate

REPO = Path(__file__).resolve().parents[4]


def _doc() -> dict[str, Any]:
    d: dict[str, Any] = json.loads((REPO / "templates/himachal_v1.json").read_text())
    return d


def _clips(doc: dict[str, Any]) -> list[dict[str, Any]]:
    return [la for la in doc["layers"] if la["type"] == "video_region" and "cutout" not in la]


def test_the_himachal_key_migrates_and_stays_valid() -> None:
    old = _doc()
    new = migrate(old)
    assert new["schemaVersion"] == "1.1" and old["schemaVersion"] == "1.0"  # input untouched
    assert check_project(new) == []
    flash = next(la for la in new["layers"] if la["id"] == "hero_flash")
    assert [u["name"] for u in flash["presets"]] == ["silhouette_white"]
    assert not any(e["type"] == "silhouette_white" for e in flash["effects"])
    assert migrate(new) == new  # 1.1 passes through


def test_every_1_0_edit_becomes_presets_and_blocks() -> None:
    doc = _doc()
    a, b, c, d, e = _clips(doc)[1:6]
    a["transitionIn"] = {"type": "fade", "durationMs": 100}
    a["transitionOut"] = {"type": "zoom_blur", "durationMs": 66}
    a["effects"] = [{"type": "grid_lines", "params": {"cols": 8, "rows": 6, "color": "#202020",
                                                       "width": 0.002}}]  # fmt: skip
    b["transitionIn"] = {"type": "grid_reveal", "durationMs": 66, "cols": 2, "rows": 2,
                         "order": [3, 0, 2, 1]}  # fmt: skip
    c["transitionIn"] = {"type": "shape_wipe", "durationMs": 66, "shape": "star"}
    c["effects"] = [{"type": "color_grade", "params": {"look": "sepia", "strength": 0.8}}]
    d["transitionIn"] = {"type": "glitch", "durationMs": 66}
    d["effects"] = [{"type": "invert", "params": {"fromMs": 0, "toMs": 33}}]
    e["transitionOut"] = {"type": "flash", "durationMs": 66}
    assert check_project(doc) == []

    new = migrate(doc)
    assert check_project(new) == []
    na, nb, nc, nd, ne = (next(la for la in new["layers"] if la["id"] == x["id"])
                          for x in (a, b, c, d, e))  # fmt: skip
    names = lambda la: [u["name"] for u in la["presets"]]  # noqa: E731
    assert names(na) == ["fade_in", "zoom_blur_out"] and na["effects"] == []
    grid = next(la for la in new["layers"] if la["id"] == f"{a['id']}_grid")
    assert grid["fill"]["kind"] == "grid" and [u["name"] for u in grid["presets"]] == ["fade_in"]
    assert nb["clip"]["shape"] == "tiles" and names(nb) == ["reveal"]
    assert nc["clip"] == {"shape": "star"} and names(nc) == ["reveal", "sepia"]
    assert nd["slices"] == {"count": 6, "seed": 0} and names(nd) == ["glitch", "negative"]
    flash = next(la for la in new["layers"] if la["id"] == f"{e['id']}_flash_out")
    assert flash["endMs"] == e["endMs"] and [u["name"] for u in flash["presets"]] == ["flash_out"]
    for la in (na, nb, nc, nd, ne):
        assert la["transitionIn"]["type"] == "cut"
        assert la.get("transitionOut", {"type": "cut"})["type"] == "cut"
