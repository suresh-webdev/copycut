from typing import Any

from copycut_analyzer.layout import drop_lopsided_masks


def clip(y: float, h: float, box: float = 1.0) -> dict[str, Any]:
    return {
        "geometry": {"keyframes": [{"w": 1.0, "h": box}]},
        "mask": {"keyframes": [{"y": 0.0, "h": 1.0}, {"y": y, "h": h}]},
    }


def test_only_a_one_sided_mask_on_a_full_frame_clip_is_dropped() -> None:
    dark, bars, letterboxed = clip(0.0, 0.3), clip(0.2, 0.6), clip(0.0, 0.3, box=0.5)
    drop_lopsided_masks({"layers": [dark, bars, letterboxed]}, 0.03)
    assert "mask" not in dark
    assert "mask" in bars and "mask" in letterboxed
