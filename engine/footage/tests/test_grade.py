from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
import torch

from copycut_footage.colour import ClipStats, colour_sums, stats_from_sums
from copycut_footage.config import MatchConfig
from copycut_footage.grade import (
    GradeConfig,
    _grade_rows,
    _sections_by_slot,
    apply,
    apply_grade,
    classify,
    correct,
    grade_project,
    measure,
    reel_mid,
)
from copycut_footage.match import Models, build_profile

CFG = GradeConfig.load()
REPO = Path(__file__).resolve().parents[3]


def _stats(**kw: object) -> ClipStats:
    base: dict[str, object] = {
        "black": 0.05, "mid": 0.45, "white": 0.9, "sat": 0.3, "warmth": 0.0, "neutral": None,
        "green": 0.0, "blue": 0.0,
    }  # fmt: skip
    return ClipStats(**{**base, **kw})  # type: ignore[arg-type]


def test_measure_reads_levels_light_colour_and_neutrals() -> None:
    grey = [(0.5, 0.5, 0.52)] * 50
    ramp = [(v / 100, v / 100, v / 100) for v in range(80)]  # darker than the sunlit area
    sunlit = [(1.0, 0.8, 0.5)] * 20
    s = measure(grey + ramp + sunlit, CFG)
    assert s.black < 0.1 and 0.4 < s.mid < 0.6 and s.white > 0.8
    assert s.warmth > CFG.golden_warmth  # brightest pixels are the warm ones
    assert s.neutral is not None and s.neutral[2] > s.neutral[0]  # slight blue cast seen
    assert measure([(1.0, 0.0, 0.0)] * 10, CFG).neutral is None  # no grey anywhere
    with pytest.raises(ValueError):
        measure([], CFG)


@pytest.mark.parametrize(
    ("kw", "light"),
    [
        ({"mid": 0.1}, "night"),
        ({"warmth": 0.2}, "golden"),
        ({"mid": 0.3, "warmth": -0.1}, "blue_hour"),
        ({"black": 0.3, "white": 0.6}, "flat"),
        ({}, "day"),
    ],
)
def test_classify(kw: dict[str, float], light: str) -> None:
    assert classify(_stats(**kw), CFG) == light


def test_flat_clip_gets_more_contrast_within_the_cap() -> None:
    s = _stats(black=0.3, white=0.6)
    c = correct(s, "flat", 0.45, CFG)
    assert 1.0 < c.scale <= CFG.max_gain
    assert apply(0.3, 1, c) < 0.3 and apply(0.6, 1, c) > 0.6


def test_uniform_surface_is_not_stretched() -> None:
    c = correct(_stats(black=0.8, mid=0.81, white=0.82), "flat", 0.45, CFG)
    assert (c.scale, c.offset) == (1.0, 0.0)
    assert apply(0.81, 1, c) > 0.75  # a light sky stays light


def test_dark_day_clip_is_brightened_but_night_is_not() -> None:
    dark = _stats(mid=0.25)
    assert apply(0.25, 1, correct(dark, "day", 0.45, CFG)) > 0.25
    night = _stats(black=0.0, mid=0.1, white=0.5)
    c = correct(night, "night", 0.45, CFG)
    assert c.gamma >= 1.0
    assert apply(0.5, 1, c) <= 0.5 + 1e-6  # highlights not pushed up
    assert apply(0.0, 1, c) < 0.03  # blacks stay deep


def test_white_balance_fixes_a_cast_but_golden_hour_keeps_its_warmth() -> None:
    cast = (0.55, 0.5, 0.42)  # warm-yellow cast on a grey wall
    day = correct(_stats(neutral=cast), "day", 0.45, CFG).gains
    assert day[0] < 1.0 < day[2]  # red down, blue up
    assert all(abs(g - 1) <= CFG.wb_max_change + 1e-9 for g in day)
    golden = correct(_stats(neutral=cast, warmth=0.2), "golden", 0.45, CFG).gains
    assert golden[0] == pytest.approx(golden[2])  # warm/cool balance untouched


def test_reel_mid_ignores_night_and_stays_in_range() -> None:
    clips = [(_stats(mid=0.3), "day"), (_stats(mid=0.35), "day"), (_stats(mid=0.05), "night")]
    assert reel_mid(clips, CFG) == CFG.min_mid  # type: ignore[arg-type]
    assert reel_mid([], CFG) == pytest.approx((CFG.min_mid + CFG.max_mid) / 2)


def test_chapters_share_a_look_and_match_exposure_to_local_shots() -> None:
    mids = {"trail1": 0.31, "trail2": 0.35, "river1": 0.56, "river2": 0.60, "exit": 0.45}
    project = {
        "music": {"sections": [{"startMs": at} for at in (0, 2000, 4000)]},
        "layers": [_region(slot, None, startMs=i * 1000) for i, slot in enumerate(mids)],
    }
    measured = [(slot, {}, _stats(mid=mid), "day") for slot, mid in mids.items()]
    reel_target, rows, _ = _grade_rows(measured, CFG, _sections_by_slot(project))  # type: ignore[arg-type]
    assert [r["targetMid"] for r in rows] == [CFG.min_mid] * 2 + [CFG.max_mid] * 2 + [reel_target]
    assert len({r["look"] for r in rows}) == 1


def _region(slot: str, source: dict[str, Any] | None, **extra: Any) -> dict[str, Any]:
    return {"type": "video_region", "slot": {"slotId": slot, "source": source}, **extra}


def test_apply_grade_puts_correction_then_look_first_and_on_linked_cutouts() -> None:
    src = {"assetId": "a", "inMs": 0, "outMs": 1000}
    old = {
        "type": "color_correct",
        "params": {"gains": [1, 1, 1], "scale": 1, "offset": 0, "gamma": 1},
    }
    old_look = {"type": "color_grade", "params": {"look": "cinematic", "strength": 0.5}}
    project = {
        "layers": [
            _region("shot_01", src, effects=[]),  # 1.1: effects are colour only (ADR 0003)
            _region("pre_01", src, cutout={"continues": "shot_01"}, effects=[old, old_look]),
            _region("shot_02", None),
            {"type": "text"},
        ]
    }
    corr = {"gains": [1.0, 1.0, 1.0], "scale": 1.1, "offset": -0.02, "gamma": 0.9}
    look = {"type": "color_grade", "params": {"look": "night", "strength": 0.8}}
    rows = [{"slotId": "shot_01", "correction": corr, "look": "night"}]
    out = apply_grade(project, rows, {"night": look})
    first, cutout, empty, _ = out["layers"]
    assert [e["type"] for e in first["effects"]] == ["color_correct", "color_grade"]
    assert cutout["effects"] == [{"type": "color_correct", "params": corr}, look]  # old replaced
    assert empty["effects"] == []
    assert project["layers"][0]["effects"] == []  # input untouched


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_grade_project_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clip = tmp_path / "clip_01.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=160x90:rate=10:duration=2",
         "-pix_fmt", "yuv420p", str(clip)],
        check=True, timeout=60,
    )  # fmt: skip
    project: dict[str, Any] = json.loads((REPO / "templates/himachal_v1.json").read_text())
    project["kind"] = "project"
    project["assets"] = [
        {"id": "clip_01", "kind": "video", "uri": clip.name, "hdr": "none", "durationMs": 2000}
    ]
    hero = next(la for la in project["layers"] if la["id"] == "hero")
    hero["slot"]["source"] = {"assetId": "clip_01", "inMs": 200, "outMs": 200 + hero["endMs"]}
    rows = grade_project(project, tmp_path, tmp_path / "out", stills=1, cfg=CFG)
    assert [r["slotId"] for r in rows] == [hero["slot"]["slotId"]]
    assert rows[0]["light"] in {"night", "golden", "blue_hour", "flat", "day"}
    graded = json.loads((tmp_path / "out/project.json").read_text())
    hero_fx = next(la for la in graded["layers"] if la["id"] == "hero")["effects"]
    assert [e["type"] for e in hero_fx[:2]] == ["color_correct", "color_grade"]
    assert (tmp_path / "out/grade.json").exists()
    assert (tmp_path / f"out/{rows[0]['slotId']}.jpg").exists()

    # graded again from the clip's profile (ADR 0004): colour measured once, no decode here
    monkeypatch.setenv("COPYCUT_MODELS_DIR", str(tmp_path / "no-models"))
    cfg = MatchConfig.load()
    prof, _ = build_profile(clip, 160, 90, cfg, tmp_path / "profiles", Models(cfg))
    assert prof.colour is not None and len(prof.colour) == 2  # 1 fps over 2 s
    with patch("copycut_footage.grade.read_pixels", side_effect=AssertionError("decoded")):
        again = grade_project(project, tmp_path, tmp_path / "out2", 0, CFG, tmp_path / "profiles")
    assert again[0]["light"] == rows[0]["light"]
    assert abs(again[0]["stats"]["mid"] - rows[0]["stats"]["mid"]) < 0.05


def test_colour_sums_of_frames_give_the_same_stats_as_measuring_their_pixels() -> None:
    """A profile stores per-frame sums (ADR 0004); any interval's stats come from adding them."""
    gen = torch.Generator().manual_seed(1)
    frames = [
        torch.randint(0, 256, (18, 32, 3), generator=gen, dtype=torch.uint8) for _ in range(3)
    ]
    frames[1][:, :16] = 128  # a grey wall: near-neutral pixels
    frames[2][..., 1] = 200  # foliage-like green cast
    pixels = [tuple(v / 255 for v in px.tolist()) for f in frames for px in f.reshape(-1, 3)]
    exact = measure(pixels, CFG)  # type: ignore[arg-type]
    rebuilt = stats_from_sums([colour_sums(f, CFG) for f in frames], CFG)
    for name in ("black", "mid", "white"):  # a 1/256 luma bin
        assert abs(getattr(rebuilt, name) - getattr(exact, name)) <= 1 / 256
    for name in ("sat", "green", "blue"):
        assert getattr(rebuilt, name) == pytest.approx(getattr(exact, name), abs=1e-9)
    assert rebuilt.warmth == pytest.approx(exact.warmth, abs=0.01)  # top 10 % cut inside a bin
    assert exact.neutral is not None and rebuilt.neutral is not None
    assert rebuilt.neutral == pytest.approx(exact.neutral, abs=1e-9)
    with pytest.raises(ValueError):
        stats_from_sums([], CFG)


def test_a_hazy_clip_at_the_stretch_cap_keeps_a_valid_offset() -> None:
    """Trip clip: black 0.38 needed offset -0.54 at the 1.5x cap (schema range +/-0.5)."""
    from copycut_footage.grade import correct

    c = correct(_stats(black=0.38, white=0.62, mid=0.5), "flat", 0.45, CFG)
    assert c.scale == CFG.max_gain and -CFG.max_offset <= c.offset <= CFG.max_offset


def test_template_look_applies_to_the_source_and_its_linked_cutout() -> None:
    src = {"assetId": "a", "inMs": 0, "outMs": 1000}
    authored = {"type": "color_grade", "params": {"look": "cinematic", "strength": 0.7}}
    project = {
        "layers": [
            _region("hero", src, effects=[authored]),
            _region("mask", src, cutout={"continues": "hero"}),
        ]
    }
    rows = [{"slotId": "hero", "correction": {"gamma": 1.1}, "look": "night"}]
    graded = apply_grade(project, rows, {}, preserve_look=True)
    for layer in graded["layers"]:
        assert layer["effects"] == [
            {"type": "color_correct", "params": {"gamma": 1.1}},
            authored,
        ]
