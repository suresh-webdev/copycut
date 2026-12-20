from typing import Any

from copycut_eval.matched_cutout_coverage import coverage


def cutout(layer: str, asset: str | None = None) -> dict[str, Any]:
    return {
        "id": layer,
        "type": "video_region",
        "cutout": {"subject": "person"},
        "slot": {"source": {"assetId": asset} if asset else None},
    }


def test_missing_and_unmasked_cutouts_do_not_count_as_bound() -> None:
    key = {"layers": [cutout(x) for x in ("a", "b", "c", "d", "e")]}
    project = {
        "layers": [
            cutout("a", "video"),
            cutout("b", "frames"),
            cutout("c", "alpha"),
            cutout("d"),
            {"id": "normal", "type": "video_region"},
        ],
        "assets": [
            {"id": "video", "uri": "video.mp4"},
            {"id": "frames", "uri": "mask", "matteFrames": {"count": 4, "fps": 30}},
            {"id": "alpha", "uri": "mask.webm", "alpha": True},
        ],
    }
    result = coverage(key, project)
    assert result.authored == 5
    assert result.bound == ["b", "c"]
    assert result.unmasked == ["a"]
    assert result.empty == ["d"]
    assert result.absent == ["e"]


def test_template_with_no_cutouts_has_no_cutout_failures() -> None:
    result = coverage({"layers": []}, {"layers": []})
    assert result.authored == 0
    assert not (result.bound or result.unmasked or result.empty or result.absent)
