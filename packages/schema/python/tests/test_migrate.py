"""1.0 → 1.1 (ADR 0003): per-type edits become presets and blocks. Renders were compared frame
by frame on real footage: identical except the flash (per-ms vs per-frame ramp, 45 dB) and grid
lines during a fade (the lines are their own layer now, 42-50 dB on the line pixels)."""

from __future__ import annotations

from typing import Any

from copycut_schema import check_project
from copycut_schema.migrate import migrate


def _clip(n: int, start: int, end: int, **extra: Any) -> dict[str, Any]:
    return {
        "id": f"c{n}", "type": "video_region", "startMs": start, "endMs": end, "zIndex": 0,
        "geometry": {"keyframes": [{"tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1}]},
        "slot": {"slotId": f"s{n}", "signature": {"refFrames": [], "minContinuousMs": end - start},
                 "source": None},
        "effects": [], "transitionIn": {"type": "cut"}, **extra,
    }  # fmt: skip


def _v1_0(*clips: dict[str, Any]) -> dict[str, Any]:
    """A 1.0 template, as stored before ADR 0003."""
    return {
        "schemaVersion": "1.0", "id": "old", "kind": "template",
        "meta": {"durationMs": 6000, "fps": 30, "width": 1080, "height": 1920},
        "background": {"type": "solid", "color": "#000000"}, "layers": list(clips),
        "provenance": {"createdBy": "hand"}, "warnings": [],
    }  # fmt: skip


def test_every_1_0_edit_becomes_presets_and_blocks() -> None:
    grid = {"type": "grid_lines", "params": {"cols": 8, "rows": 6, "color": "#202020",
                                             "width": 0.002}}  # fmt: skip
    old = _v1_0(
        _clip(1, 0, 1000, transitionIn={"type": "fade", "durationMs": 100},
              transitionOut={"type": "zoom_blur", "durationMs": 66}, effects=[grid]),
        _clip(2, 1000, 2000, transitionIn={"type": "grid_reveal", "durationMs": 66, "cols": 2,
                                           "rows": 2, "order": [3, 0, 2, 1]}),
        _clip(3, 2000, 3000, transitionIn={"type": "shape_wipe", "durationMs": 66, "shape": "star"},
              effects=[{"type": "color_grade", "params": {"look": "sepia", "strength": 0.8}}]),
        _clip(4, 3000, 4000, transitionIn={"type": "glitch", "durationMs": 66},
              effects=[{"type": "invert", "params": {"fromMs": 0, "toMs": 33}}]),
        _clip(5, 4000, 5000, transitionOut={"type": "flash", "durationMs": 66},
              effects=[{"type": "silhouette_white"}]),
        _clip(6, 5000, 6000, transitionIn={"type": "wipe", "durationMs": 66, "dir": "right"},
              effects=[{"type": "vignette"}]),
    )  # fmt: skip
    new = migrate(old)
    assert old["schemaVersion"] == "1.0" and "transitionIn" in old["layers"][0]  # input untouched
    assert check_project(new) == []
    layer = {la["id"]: la for la in new["layers"]}
    names = lambda la: [u["name"] for u in la.get("presets", [])]  # noqa: E731
    assert all("transitionIn" not in la and "transitionOut" not in la for la in new["layers"])
    assert names(layer["c1"]) == ["fade_in", "zoom_blur_out"] and layer["c1"]["effects"] == []
    assert layer["c1_grid"]["fill"]["kind"] == "grid" and names(layer["c1_grid"]) == ["fade_in"]
    assert layer["c2"]["clip"]["shape"] == "tiles" and names(layer["c2"]) == ["reveal"]
    assert layer["c3"]["clip"] == {"shape": "star"} and names(layer["c3"]) == ["reveal", "sepia"]
    assert layer["c4"]["slices"] == {"count": 6, "seed": 0}
    assert names(layer["c4"]) == ["glitch", "negative"]
    assert names(layer["c5"]) == ["silhouette_white"]
    assert names(layer["c5_flash_out"]) == ["flash_out"] and layer["c5_flash_out"]["endMs"] == 5000
    assert layer["c6"]["clip"] == {"shape": "rect", "dir": "right"} and names(layer["c6"]) == [
        "reveal"
    ]
    # a 1.0 effect that was never drawn is dropped, and said so
    assert any(w["layerId"] == "c6" and "vignette" in w["message"] for w in new["warnings"])
    assert migrate(new) == new  # 1.1 passes through
