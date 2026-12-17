"""Draft adapter preserves the source clock and falls back without editing the draft."""

from pathlib import Path

import numpy as np

from copycut_eval.rise_draft import compile_draft
from copycut_eval.rise_subject import detection_frames


def example():
    layers = [
        {
            "id": name,
            "type": "video_region",
            "startMs": start,
            "endMs": end,
            "zIndex": i,
            "geometry": {"fit": "cover", "keyframes": [{"tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1}]},
            "slot": {
                "slotId": name,
                "signature": {"minContinuousMs": end - start},
                "source": {"assetId": name, "inMs": 500, "outMs": 500 + end - start},
            },
        }
        for i, (name, start, end) in enumerate([("outgoing", 0, 600), ("incoming", 600, 1200)])
    ]
    assets = [
        {
            "id": n,
            "uri": f"{n}.mp4",
            "kind": "video",
            "width": 640,
            "height": 360,
            "fps": 30,
            "durationMs": 1800,
        }
        for n in ("outgoing", "incoming")
    ]
    return {
        "schemaVersion": "1.1",
        "id": "test_subject_rise",
        "kind": "project",
        "meta": {"fps": 30, "durationMs": 1200, "width": 640, "height": 360, "styleFamily": "test"},
        "provenance": {"createdBy": "analyzer"},
        "background": {"type": "solid", "color": "#000000"},
        "assets": assets,
        "layers": layers,
    }


def event():
    return {
        "start": 12,
        "cut": 18,
        "settled": 22,
        "status": "moving_rise",
        "fit": {"params": [[0, 0, 0, 0, x] for x in (0.36, 0.30, 0.24, 0.18, 0.12, 0.06, 0)]},
    }


def test_subject_rise_keeps_source_clock_and_original_layers(tmp_path: Path):
    project = example()
    source = tmp_path / "incoming.mp4"
    source.touch()
    image = np.full((90, 160), 255, np.uint8)

    def masker(path, offset, count):
        assert (path, offset, count) == (source, 300, 10)
        return [image] * count

    draft = compile_draft(project, [event()], tmp_path, masker)
    assert draft.status == "applied"
    assert draft.project["layers"][:-1] == project["layers"]
    assert draft.project["assets"][-1]["derivedFrom"] == {"assetId": "incoming", "offsetMs": 300}
    assert draft.project["layers"][-1]["tracks"]["y"][6]["v"] == 0
    assert int(draft.masks[-1].max()) < 80


def test_failed_masks_return_same_draft(tmp_path: Path):
    project = example()
    (tmp_path / "incoming.mp4").touch()
    result = compile_draft(project, [event()], tmp_path, lambda *_: None)
    assert result.status == "no_reliable_mask"
    assert result.project is project
    assert not result.masks


def test_short_source_does_not_start_inference(tmp_path: Path):
    project = example()
    (tmp_path / "incoming.mp4").touch()
    project["layers"][1]["slot"]["source"]["inMs"] = 30

    def unexpected(*_):
        raise AssertionError("unsafe source window must not trigger the model")

    result = compile_draft(project, [event()], tmp_path, unexpected)
    assert result.status == "short_replacement"
    assert result.project is project


def test_short_detection_window_never_wraps_to_end():
    assert detection_frames(4) == (0, 1, 2)
    for count in range(4, 17):
        before, anchor, after = detection_frames(count)
        assert 0 <= before < anchor < after < count
    assert detection_frames(10) == (2, 4, 6)


def test_fractional_fps_preserves_the_original_draft(tmp_path: Path):
    project = example()
    (tmp_path / "incoming.mp4").touch()
    project["assets"][1]["fps"] = 30000 / 1001

    def unexpected(*_):
        raise AssertionError("fractional-fps footage must not use the 30 fps mask clock")

    result = compile_draft(project, [event()], tmp_path, unexpected)
    assert result.status == "unsupported_asset"
    assert result.project is project
