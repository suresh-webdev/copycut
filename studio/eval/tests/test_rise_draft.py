"""Draft adapter preserves the source clock and falls back without editing the draft."""

from pathlib import Path

import numpy as np

from copycut_eval.rise_draft import compile_draft, draft_events
from copycut_eval.rise_subject import detection_frames, make_masker, select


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
        assert (path, offset, count) == (source, 9, 10)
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


def test_ntsc_source_uses_renderer_frame_offsets(tmp_path: Path):
    project = example()
    source = tmp_path / "incoming.mp4"
    source.touch()
    project["assets"][1]["fps"] = 30000 / 1001
    # 217 ms rounds to frame 7. The six-frame lead starts at frame 1.
    project["layers"][1]["slot"]["source"].update(inMs=217, outMs=817)
    image = np.full((90, 160), 255, np.uint8)

    def masker(path, offset, count):
        assert (path, offset, count) == (source, 1, 10)
        return [image] * count

    result = compile_draft(project, [event()], tmp_path, masker)
    assert result.status == "applied"
    assert result.project["assets"][-1]["derivedFrom"]["offsetMs"] == 33


def test_unverified_source_rate_preserves_the_original_draft(tmp_path: Path):
    project = example()
    project["assets"][1]["fps"] = 25
    result = compile_draft(project, [event()], tmp_path, lambda *_: None)
    assert result.status == "unsupported_asset"
    assert result.project is project


def test_source_time_map_preserves_the_original_draft(tmp_path: Path):
    project = example()
    project["layers"][1]["timeMap"] = [{"tMs": 0, "v": 1}]
    result = compile_draft(project, [event()], tmp_path, lambda *_: None)
    assert result.project is project
    assert result.status == "no_uncropped_replacement"


def test_renderer_rounding_keeps_a_lead_that_starts_on_frame_zero(tmp_path: Path):
    project = example()
    source = tmp_path / "incoming.mp4"
    source.touch()
    left, right = project["layers"]
    left["endMs"] = right["startMs"] = 467
    left["slot"]["signature"]["minContinuousMs"] = 467
    left["slot"]["source"]["outMs"] = 967
    right["slot"]["signature"]["minContinuousMs"] = 733
    right["slot"]["source"].update(inMs=50, outMs=783)
    fitted = event()
    fitted["cut"] = 14
    fitted["fit"]["params"] = [[0, 0, 0, 0, dy] for dy in (0.25, 0.15, 0)]
    matte = np.full((90, 160), 255, np.uint8)

    def masker(path, offset, count):
        assert (path, offset, count) == (source, 0, 10)
        return [matte] * count

    result = compile_draft(project, [fitted], tmp_path, masker)
    assert result.status == "applied"
    assert result.project["assets"][-1]["derivedFrom"]["offsetMs"] == 0


def test_portrait_draft_requires_a_portrait_matte(tmp_path: Path):
    project = example()
    source = tmp_path / "incoming.mp4"
    source.touch()
    project["meta"].update(width=360, height=640)
    project["assets"][1].update(width=720, height=1280)
    wrong = np.full((90, 160), 255, np.uint8)
    right = np.full((160, 90), 255, np.uint8)
    result = compile_draft(project, [event()], tmp_path, lambda *_: [wrong] * 10)
    assert result.status == "misaligned_mask"
    assert result.project is project
    result = compile_draft(project, [event()], tmp_path, lambda *_: [right] * 10)
    assert result.status == "applied"
    assert (result.project["assets"][-1]["width"], result.project["assets"][-1]["height"]) == (
        90,
        160,
    )


def test_portrait_tracks_each_person_with_a_separate_box():
    boxes = [
        {"label": "person", "xyxy": [35, 210, 158, 590]},
        {"label": "person", "xyxy": [170, 235, 293, 585]},
    ]
    rows = [{"frame": i, "boxes": boxes} for i in (2, 4, 6)]
    plan = select(rows, (360, 640))
    assert plan["status"] == "selected"
    assert len(plan["boxes"]) == 2
    assert all(
        0 <= left < right < 360 and 0 <= top < bottom < 640
        for left, top, right, bottom in plan["boxes"]
    )


def test_missing_models_report_reason_without_sampling(tmp_path: Path):
    details = {}

    def unexpected(*_):
        raise AssertionError("missing model files should skip frame sampling")

    masker = make_masker(tmp_path, unexpected, diagnostics=details)
    assert masker(tmp_path / "clip.mp4", 1, 6) is None
    assert details == {"maskStatus": "model_file_unavailable"}


def test_localized_draft_is_opt_in_and_preserves_measured_motion(tmp_path: Path):
    project = example()
    (tmp_path / "incoming.mp4").touch()
    lead = {
        "firstVisible": 12,
        "firstMatched": 12,
        "cut": 18,
        "settled": 22,
        "shifts": [42, 35, 29, 20, 9, 3],
        "maxMatchError": 0.035,
    }
    report = {
        "reference": "clip.mp4",
        "subjectLeads": [],
        "bandedBlends": [],
        "localizedLeads": [lead],
    }
    image = np.full((90, 160), 255, np.uint8)

    def masker(*_):
        return [image] * 10

    assert compile_draft(project, draft_events(report), tmp_path, masker).project is project
    result = compile_draft(project, draft_events(report, localized=True), tmp_path, masker)
    assert result.status == "applied"
    assert result.project["layers"][:-1] == project["layers"]
    assert [key["v"] for key in result.project["layers"][-1]["tracks"]["y"]] == [
        *(q / 64 for q in lead["shifts"]),
        0,
        0,
        0,
        0,
    ]
    lead["firstMatched"] += 1
    assert draft_events(report, localized=True) == []
    lead["firstMatched"] -= 1
    report["localizedLeads"].append(lead)
    assert draft_events(report, localized=True) == []
