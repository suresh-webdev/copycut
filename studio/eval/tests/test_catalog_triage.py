from copycut_eval.catalog_triage import assess


def test_good_fit_cannot_hide_a_missing_subject_cutout_or_changed_timing() -> None:
    main = {"id": "main", "type": "video_region", "startMs": 0, "endMs": 500}
    subject = {"id": "subject", "type": "video_region", "cutout": {"continues": "main"}}
    report = assess(
        {"layers": [main, subject]},
        {"layers": [{**main, "endMs": 600}]},
        {"ok": True, "percent": 100},
    )
    assert report["blockers"] == ["cutout_binding", "main_shot_timing"]
    assert report["cutouts"]["absent"] == ["subject"]
    assert not report["readyForDeviceTrial"]


def test_good_fit_and_unchanged_timing_qualify_only_for_device_trial() -> None:
    shot = {"id": "main", "type": "video_region", "startMs": 0, "endMs": 500}
    report = assess({"layers": [shot]}, {"layers": [shot]}, {"ok": True, "percent": 100})
    assert report["readyForDeviceTrial"]
    assert report["blockers"] == []
    blind = assess({"layers": [shot]}, {"layers": [shot]}, {"ok": True, "percent": 100}, False)
    assert blind["blockers"] == ["look_unchecked"]  # a full fit nobody could check is not a pass
    assert not blind["readyForDeviceTrial"]
    bad = assess({"layers": [shot]}, {"layers": [shot]}, {"ok": False, "percent": 60})
    assert bad["blockers"] == ["gallery_fit"]
    assert not bad["readyForDeviceTrial"]


def test_coverage_score_does_not_hide_weak_main_shots() -> None:
    shot = {"id": "main", "type": "video_region", "startMs": 0, "endMs": 500}
    project = {
        "layers": [shot],
        "warnings": [
            {"code": "FOOTAGE_WEAK", "layerId": "main"},
            {"code": "FOOTAGE_WEAK", "layerId": "main"},
            {"code": "FOOTAGE_WEAK", "layerId": "not_a_main_shot"},
        ],
    }
    result = assess({"layers": [shot]}, project, {"ok": True, "percent": 100})
    assert result["galleryFitPercent"] == 100
    assert result["weakMainShots"] == ["main"]
