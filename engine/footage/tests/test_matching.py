from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import torch

from copycut_footage.assign import Candidate, SlotSpec, assign, shortlist
from copycut_footage.candidates import Shot, Window
from copycut_footage.config import MatchConfig
from copycut_footage.features import FrameFeat, parse_metadata, split_shots
from copycut_footage.fill import (
    FootageAsset,
    describe_needed,
    fill_project,
)
from copycut_footage.match import build_candidates, match
from copycut_footage.scoring import (
    WindowStats,
    beat_fit,
    energy,
    energy_scale,
    pace_fit,
    score_window,
    slot_pace,
    window_stats,
)
from copycut_schema import check_project

REPO = Path(__file__).resolve().parents[3]
CFG = MatchConfig.load()


def _frame(t: int, **kw: float) -> FrameFeat:
    base = {"luma": 120.0, "sat": 50.0, "warmth": 0.0, "blur": 2.0, "motion": 0.5, "scene": 0.0}
    return FrameFeat(t_ms=t, **{**base, **kw})


def _stats(**kw: float) -> WindowStats:
    base = {"luma": 120.0, "sat": 50.0, "warmth": 0.0, "blur": 2.0, "motion": 0.5}
    return WindowStats(motion_spread=0.0, **{**base, **kw})


@pytest.fixture
def template() -> dict[str, Any]:
    data: dict[str, Any] = json.loads((REPO / "templates/himachal_v1.json").read_text())
    return data


def test_weights_are_normalised() -> None:
    total = CFG.weight_similarity + CFG.weight_motion + CFG.weight_quality
    rest = CFG.weight_needs + CFG.weight_subject + CFG.weight_role
    rest += CFG.weight_pace + CFG.weight_beat + CFG.weight_size + CFG.weight_interest
    rest += CFG.weight_framing
    assert total + rest == pytest.approx(1.0)
    assert 0 < CFG.min_quality < 1 and 0 < CFG.good <= 1


def test_parse_metadata_reads_one_frame_per_block() -> None:
    text = (
        "frame:0    pts:0       pts_time:0\n"
        "lavfi.signalstats.YAVG=120.8\nlavfi.signalstats.UAVG=120\nlavfi.signalstats.VAVG=140\n"
        "lavfi.signalstats.SATAVG=60\nlavfi.signalstats.YDIF=0\nlavfi.blur=4.5\n"
        "frame:1    pts:512     pts_time:0.2\n"
        "lavfi.signalstats.YAVG=100\nlavfi.signalstats.YDIF=7.5\nlavfi.scd.score=33.1\n"
    )
    first, second = parse_metadata(text)
    assert (first.t_ms, first.luma, first.warmth, first.blur) == (0, 120.8, 20.0, 4.5)
    assert (second.t_ms, second.motion, second.scene) == (200, 7.5, 33.1)
    assert parse_metadata("") == []


def test_split_shots_cuts_on_scene_spikes_and_drops_slivers() -> None:
    frames = [_frame(t) for t in range(0, 4000, 200)]
    frames[10] = _frame(2000, scene=40.0)  # a real cut at 2.0 s
    frames[11] = _frame(2200, scene=40.0)  # another cut 0.2 s later: a sliver too short to use
    shots = split_shots("a", frames, 4000, CFG.scene_threshold, CFG.min_shot_ms)
    # the sliver is dropped, never merged: no shot may contain a cut
    assert shots == [Shot("a", 0, 2000), Shot("a", 2200, 4000)]
    assert split_shots("a", [], 1000, CFG.scene_threshold, CFG.min_shot_ms) == [Shot("a", 0, 1000)]


def test_window_stats_uses_frames_inside_or_the_nearest_one() -> None:
    frames = [_frame(0, luma=10), _frame(200, luma=100), _frame(400, luma=200)]
    inside = window_stats(frames, 150, 450)
    assert inside is not None and inside.luma == pytest.approx(150)
    short = window_stats(frames, 210, 260)  # shorter than the sampling interval
    assert short is not None and short.luma == 100
    assert window_stats([], 0, 100) is None


def test_scoring_prefers_footage_that_fits_the_slot() -> None:
    still_warm = {"colorMood": "warm", "motion": {"type": "static", "speed": "slow"}}
    # colour is not scored: ungraded footage must not lose to footage that looks pre-graded
    assert score_window(still_warm, _stats(warmth=15), CFG) == score_window(
        still_warm, _stats(warmth=-15, luma=40, sat=10), CFG
    )
    assert score_window(still_warm, _stats(motion=0.5), CFG) > score_window(
        still_warm, _stats(motion=8.0), CFG
    )
    moving = {"motion": {"type": "pan", "speed": "medium"}}
    assert score_window(moving, _stats(motion=6.0), CFG) > score_window(
        moving, _stats(motion=0.2), CFG
    )
    assert score_window({}, _stats(blur=2.0), CFG) > score_window({}, _stats(blur=12.0), CFG)
    assert 0.0 <= score_window(still_warm, _stats(blur=50, luma=5, motion=90), CFG) <= 1.0


def test_assign_spreads_picks_over_files() -> None:
    def cand(asset: str, start: int, score: float) -> Candidate:
        return Candidate(Window(asset, start, start + 1000), score, _stats())

    slots = [SlotSpec(f"s{i}", 1000) for i in range(4)]
    options = {
        s.slot_id: [cand("a", 2000 * i, 0.9), cand("b", 2000 * i, 0.8)] for i, s in enumerate(slots)
    }
    picks = assign(slots, options, CFG)
    assets = [p.window.asset_id for p in picks.values() if p]
    assert assets.count("b") >= 1  # a slightly better file does not take every slot


def test_adjacent_slots_stay_empty_when_only_the_same_take_is_available() -> None:
    candidate = Candidate(Window("one", 0, 900), 0.9, _stats())
    slots = [SlotSpec("a", 900, 0), SlotSpec("b", 900, 900)]
    picks = assign(slots, {"a": [candidate], "b": [candidate]}, CFG)
    assert picks == {"a": candidate, "b": None}


def test_assign_does_not_reuse_the_same_footage() -> None:
    best = Candidate(Window("a", 0, 1000), 0.9, _stats())
    other = Candidate(Window("a", 5000, 6000), 0.8, _stats())
    slots = [SlotSpec("s1", 1000), SlotSpec("s2", 1000)]
    picks = assign(slots, {"s1": [best, other], "s2": [best, other]}, CFG)
    assert {p.window.in_ms for p in picks.values() if p} == {0, 5000}


def test_a_shot_that_looks_like_one_already_used_loses_to_a_different_one() -> None:
    """The same view twice (one clip reused, or one place filmed twice) reads as repetition."""
    beach = torch.nn.functional.normalize(torch.tensor([1.0, 0.0, 0.0]), dim=0)
    beach_again = torch.nn.functional.normalize(torch.tensor([0.98, 0.2, 0.0]), dim=0)
    forest = torch.nn.functional.normalize(torch.tensor([0.0, 0.0, 1.0]), dim=0)
    first = Candidate(Window("a", 0, 1000), 0.9, _stats(), look=beach)
    same_view = Candidate(Window("b", 0, 1000), 0.85, _stats(), look=beach_again)
    different = Candidate(Window("c", 0, 1000), 0.75, _stats(), look=forest)
    slots = [SlotSpec("s1", 1000), SlotSpec("s2", 1000)]
    picks = assign(slots, {"s1": [first], "s2": [same_view, different]}, CFG)
    assert picks["s2"] is different
    plain = [Candidate(c.window, c.score, c.stats) for c in (same_view, different)]
    no_looks = assign(slots, {"s1": [Candidate(first.window, 0.9, _stats())], "s2": plain}, CFG)
    assert no_looks["s2"] is plain[0]  # without looks only scores and the old penalties decide


def test_the_first_and_last_slots_are_the_opening_and_the_closing(
    template: dict[str, Any],
) -> None:
    from copycut_footage.match import slot_role

    regions = sorted((la for la in template["layers"] if la["type"] == "video_region"
                      and "cutout" not in la), key=lambda la: la["startMs"])  # fmt: skip
    assert slot_role(template, regions[0], CFG) == "opener"
    assert slot_role(template, regions[-1], CFG) == "closer"
    assert slot_role(template, regions[len(regions) // 2], CFG) is None
    regions[-1]["slot"]["signature"]["role"] = "people"  # the template's own role wins
    assert slot_role(template, regions[-1], CFG) == "people"


def test_a_shortlist_is_good_and_different() -> None:
    """Every place on a slot's list could be the same view; the global search then had
    nothing different to pick."""
    v = lambda *x: torch.nn.functional.normalize(torch.tensor(x), dim=0)  # noqa: E731
    same = [
        Candidate(Window(f"a{i}", 0, 1000), 0.9 - i * 0.01, _stats(), look=v(1.0, 0.0, 0.01 * i))
        for i in range(4)
    ]
    other = Candidate(Window("b", 0, 1000), 0.8, _stats(), look=v(0.0, 1.0, 0.0))
    plain = shortlist([*same, other], 2, 2, diversity=0.0)
    varied = shortlist([*same, other], 2, 2, diversity=0.5)
    assert other not in plain and other in varied and same[0] in varied


def test_assign_reports_slots_without_candidates() -> None:
    only = Candidate(Window("a", 0, 1000), 0.9, _stats())
    picks = assign([SlotSpec("s1", 1000), SlotSpec("s2", 9000)], {"s1": [only], "s2": []}, CFG)
    assert picks["s1"] is only and picks["s2"] is None


def test_fill_project_fills_weak_fits_and_leaves_only_gated_slots_empty(
    template: dict[str, Any],
) -> None:
    """ADR 0004: a weak content fit is still used (and noted); only a slot where no window
    passed the quality gate (pick None) stays empty."""
    asset = FootageAsset("clip_01", 600_000, 1920, 1080, 30.0, "clip_01.mp4")
    regions = sorted(
        (la for la in template["layers"] if la["type"] == "video_region" and "cutout" not in la),
        key=lambda la: la["startMs"],
    )
    picks: dict[str, Candidate | None] = {}
    cursor = 0
    for i, layer in enumerate(regions):
        length = layer["endMs"] - layer["startMs"]
        score = (0.9, 0.5, 0.1)[i % 3]  # good, weak, very weak: all used
        pick = Candidate(Window("clip_01", cursor, cursor + length), score, _stats())
        picks[layer["slot"]["slotId"]] = None if i % 4 == 3 else pick  # no window passed
        cursor += length
    project, summary = fill_project(template, [asset], picks, CFG)
    assert check_project(project) == []
    assert summary.good + summary.usable + summary.missing == len(regions)
    assert summary.missing == sum(1 for p in picks.values() if p is None) > 0
    assert summary.cutouts_waiting == 5
    by_id = {la["id"]: la for la in project["layers"]}
    for warning in project["warnings"]:
        if warning["code"] == "FOOTAGE_MISSING":
            assert by_id[warning["layerId"]]["slot"]["source"] is None
    assert template["kind"] == "template"  # input untouched


def test_a_cut_out_adapts_when_its_clip_has_no_subject_to_cut_out(
    template: dict[str, Any],
) -> None:
    """ADR 0004: the shot still plays; only the cut-out goes, and the user is told why."""
    asset = FootageAsset("clip_01", 600_000, 1920, 1080, 30.0, "clip_01.mp4")
    hero = next(la for la in template["layers"] if la["id"] == "hero")  # hero_cut, hero_flash
    length = hero["endMs"] - hero["startMs"]
    window = Window("clip_01", 0, length)
    no_person = {hero["slot"]["slotId"]: Candidate(window, 0.6, _stats(), needs=0.1)}
    project, summary = fill_project(template, [asset], no_person, CFG)
    ids = {la["id"] for la in project["layers"]}
    assert "hero_cut" not in ids and "hero_flash" not in ids and "hero" in ids
    assert summary.adapted == 2 and check_project(project) == []
    notes = [w for w in project["warnings"] if w["code"] == "EDIT_ADAPTED"]
    assert {w["layerId"] for w in notes} == {"hero"} and "cut-out" in notes[0]["message"]
    with_person = {hero["slot"]["slotId"]: Candidate(window, 0.6, _stats(), needs=0.9)}
    kept, summary = fill_project(template, [asset], with_person, CFG)
    assert "hero_cut" in {la["id"] for la in kept["layers"]} and summary.adapted == 0


def test_a_reframed_slot_is_still_a_valid_project(template: dict[str, Any]) -> None:
    asset = FootageAsset("clip_01", 600_000, 1920, 1080, 30.0, "clip_01.mp4")
    hero = next(la for la in template["layers"] if la["id"] == "hero")
    slot = hero["slot"]["slotId"]
    pick = Candidate(Window("clip_01", 0, hero["endMs"] - hero["startMs"]), 0.8, _stats())
    crop = {"x": 0.0, "y": 0.0, "w": 0.3164, "h": 1.0}
    project, _ = fill_project(template, [asset], {slot: pick}, CFG, crops={slot: crop})
    filled = next(la for la in project["layers"] if la["id"] == "hero")
    assert filled["slot"]["source"]["crop"] == crop and check_project(project) == []


def test_matching_works_from_profiles_alone_without_any_media(template: dict[str, Any]) -> None:
    """ADR 0005: the phone sends each clip's facts and profile; no video reaches the matcher."""
    from copycut_footage.colour import colour_sums
    from copycut_footage.describe import Box, Description
    from copycut_footage.grade import GradeConfig
    from copycut_footage.match import match_profiles
    from copycut_footage.profile import Profile

    person = [Description(t, "a man walking", [Box("person", 0.05, 0.2, 0.25, 0.95)])
              for t in range(0, 60_000, 2000)]  # fmt: skip
    colour = [(0, colour_sums(torch.full((4, 4, 3), 110, dtype=torch.uint8), GradeConfig.load()))]
    clips = [
        (FootageAsset(f"clip_0{i}", 60_000, 1920, 1080, 30.0, f"clip_0{i}.mp4"),
         Profile([_frame(t) for t in range(0, 60_000, 200)], [_frame(0)], None, person, colour))
        for i in (1, 2)
    ]  # fmt: skip
    project, summary, descs = match_profiles(template, clips, CFG)
    assert check_project(project) == [] and set(descs) == {"clip_01", "clip_02"}
    assert summary.good + summary.usable > 0
    assert any(
        [effect["type"] for effect in layer.get("effects", [])][:2]
        == ["color_correct", "color_grade"]
        for layer in project["layers"]
    )
    crops = [la["slot"]["source"].get("crop") for la in project["layers"]
             if la["type"] == "video_region" and la["slot"].get("source")]  # fmt: skip
    assert any(c is not None and c["x"] < 0.1 for c in crops)  # reframed onto the person


def test_missing_footage_is_described_in_plain_language(template: dict[str, Any]) -> None:
    layer = next(la for la in template["layers"] if la["id"] == "feat_04")
    text = describe_needed(layer)
    assert text.startswith("Needs a medium shot of people with a pan")
    assert "0.5 s" in text and len(text) <= 500


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_end_to_end_on_generated_footage(
    template: dict[str, Any],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Real ffmpeg analysis on synthetic clips: the result is a valid, continuous project, and a
    second match reads the stored profiles (no decode) and gives the same project."""
    monkeypatch.setenv("COPYCUT_MODELS_DIR", str(tmp_path / "no-models"))  # no model in unit tests
    footage = tmp_path / "footage"
    footage.mkdir()
    sources = {
        "calm.mp4": "color=c=0x2a4f7a:s=640x360:d=20:r=30",  # still, cool
        "busy.mp4": "testsrc2=s=640x360:d=20:r=30",  # moving, saturated
    }
    for name, source in sources.items():
        subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", source, "-pix_fmt", "yuv420p",
             str(footage / name)],
            check=True, timeout=120,
        )  # fmt: skip
    project, summary = match(
        template, sorted(footage.iterdir()), tmp_path / "public", CFG, tmp_path / "profiles"
    )
    assert check_project(project) == []
    assert {a["id"] for a in project["assets"]} == {"clip_01", "clip_02"}
    assert summary.good + summary.usable > 0
    assert (tmp_path / "public" / "clip_01.mp4").exists()
    assert capsys.readouterr().out.count("analysed") == 2
    again, _ = match(
        template, sorted(footage.iterdir()), tmp_path / "public", CFG, tmp_path / "profiles"
    )
    assert again == project and capsys.readouterr().out.count("profile reused") == 2


def test_blurred_or_dark_footage_never_becomes_a_candidate(template: dict[str, Any]) -> None:
    sharp = [_frame(t) for t in range(0, 30_000, 200)]
    blurred = [_frame(t, blur=12.0) for t in range(0, 30_000, 200)]
    dark = [_frame(t, luma=8.0) for t in range(0, 30_000, 200)]
    frames = {"ok": sharp, "blurred": blurred, "dark": dark}
    shots = [Shot(a, 0, 30_000) for a in frames]
    _, cands = build_candidates(template, shots, frames, CFG)
    assert all(c.window.asset_id == "ok" for cs in cands.values() for c in cs)


def test_candidates_skip_cutout_layers(template: dict[str, Any]) -> None:
    frames = {"a": [_frame(t) for t in range(0, 30_000, 200)]}
    slots, cands = build_candidates(template, [Shot("a", 0, 30_000)], frames, CFG)
    ordinary = {
        la["slot"]["slotId"]
        for la in template["layers"]
        if la["type"] == "video_region" and "cutout" not in la
    }
    assert len(slots) == 76 and {s.slot_id for s in slots} == set(cands) == ordinary


def test_fill_project_keeps_hdr_flag(template: dict[str, Any]) -> None:
    asset = FootageAsset("clip_01", 600_000, 1080, 1920, 30.0, "clip_01.mp4", "hlg")
    project, _ = fill_project(template, [asset], {}, CFG)
    assert project["assets"][0]["hdr"] == "hlg"


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
@pytest.mark.parametrize("hwaccel", ["", "videotoolbox"])
def test_one_decode_feeds_analysis_cuts_and_embedding_frames(tmp_path: Path, hwaccel: str) -> None:
    from copycut_footage.features import decode

    clip = tmp_path / "c.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=2",
         "-pix_fmt", "yuv420p", str(clip)],
        check=True, timeout=60,
    )  # fmt: skip
    got = decode(clip, 5, 160, (1.0, 64, 36), hwaccel)  # unsupported hwaccel falls back
    assert len(got.frames) == 10  # 5 fps x 2 s
    assert len(got.scenes) == 60  # every frame: cuts need full frame rate
    assert len(got.rgb) == 2 * 64 * 36 * 3  # 1 fps x 2 s embedding frames
    assert decode(clip, 5, 160, None, "").rgb == b""


def test_one_strong_file_cannot_fill_the_whole_shortlist() -> None:
    from copycut_footage.assign import shortlist

    def c(asset: str, start: int, score: float) -> Candidate:
        return Candidate(Window(asset, start, start + 1000), score, _stats())

    # the trip footage: one sharp static clip outscored everything in every window
    options = [c("night", i * 1000, 0.95 - i * 0.001) for i in range(20)] + [c("valley", 0, 0.7)]
    picked = shortlist(options, 8, 2)
    assert [p.window.asset_id for p in picked] == ["night", "night", "valley"]


def test_slots_are_holds_beats_or_flashes_by_length() -> None:
    assert [slot_pace(n, CFG) for n in (3000, 1500, 700, 400, 133)] == [
        "hold", "hold", "beat", "beat", "flash",
    ]  # fmt: skip


def test_energy_is_judged_against_the_users_own_footage() -> None:
    frames = {"a": [_frame(i * 200, motion=float(i)) for i in range(11)]}  # motions 1..10 ranked
    scale = energy_scale(frames)
    assert len(scale) == 10  # the first frame has nothing before it
    assert energy(scale, 1.0) == 0.0 and energy(scale, 10.0) == 0.9 and energy(scale, 99.0) == 1.0
    assert energy([], 5.0) == 0.5


def test_holds_want_calm_sharp_shots_and_flashes_want_movement() -> None:
    assert pace_fit("hold", 0.1, 1.0, 1.0) > pace_fit("hold", 0.9, 1.0, 1.0)  # type: ignore[operator]
    assert pace_fit("hold", 0.1, 1.0, 1.0) > pace_fit("hold", 0.1, 0.2, 1.0)  # type: ignore[operator]
    assert pace_fit("hold", 0.1, 1.0, 1.0) > pace_fit("hold", 0.1, 1.0, 0.3)  # type: ignore[operator]
    assert pace_fit("flash", 0.9, 0.5, 1.0) > pace_fit("flash", 0.1, 0.5, 1.0)  # type: ignore[operator]
    assert pace_fit("beat", 0.5, 1.0, 1.0) is None  # judged by beat_fit


def test_the_action_peak_should_land_on_a_beat() -> None:
    # a burst of motion 600 ms into the window; the slot starts at 10 000 ms on the Reel
    frames = [_frame(t, motion=12.0 if t == 600 else 2.0) for t in range(0, 1200, 200)]
    on = beat_fit(frames, 0, 1000, 10_000, [10_600], CFG)
    off = beat_fit(frames, 0, 1000, 10_000, [10_200], CFG)
    assert on == pytest.approx(1.0) and off == pytest.approx(0.0)
    flat = [_frame(t, motion=2.0) for t in range(0, 1200, 200)]
    assert beat_fit(flat, 0, 1000, 10_000, [10_600], CFG) == 0.0  # no action moment at all
    assert beat_fit(frames, 0, 1000, 10_000, [], CFG) is None  # no beat in the slot


def test_showcase_slots_choose_before_montage_flashes() -> None:
    """The best shot goes to the hold even though a flash comes first in the timeline (the
    look-alike penalty would otherwise keep the hold from that view)."""
    hero = Candidate(Window("a", 0, 3000), 0.9, _stats())
    plain = Candidate(Window("b", 0, 3000), 0.6, _stats())
    flash = SlotSpec("flash", 133, start_ms=0, importance=CFG.importance["flash"])
    hold = SlotSpec("hold", 3000, start_ms=5000, importance=CFG.importance["hold"])
    picks = assign([flash, hold], {"flash": [hero, plain], "hold": [hero, plain]}, CFG)
    assert picks["hold"] is hero and picks["flash"] is plain


def test_shot_size_follows_the_reference_and_only_people_are_measured() -> None:
    from copycut_footage.describe import Box, Description
    from copycut_footage.fit import size_fit

    def seen(*boxes: Box) -> list[Description]:
        return [Description(0, "", list(boxes))]

    lab, lo, hi = CFG.labels, CFG.size_medium_from, CFG.size_close_from
    full_body = Box("person", 0.45, 0.4, 0.55, 0.9)  # 5 % of the frame
    waist_up = Box("person", 0.2, 0.3, 0.8, 1.0)  # 42 %
    face_fill = Box("person", 0.0, 0.1, 1.0, 1.0)  # 90 %
    assert size_fit("wide", seen(full_body), lab, lo, hi) == 1.0
    assert size_fit("medium", seen(waist_up), lab, lo, hi) == 1.0
    assert size_fit("close", seen(face_fill), lab, lo, hi) == 1.0
    assert size_fit("wide", seen(face_fill), lab, lo, hi) == 0.0
    assert size_fit("medium", seen(face_fill), lab, lo, hi) == 0.5
    mountain = Box("mountain", 0.0, 0.0, 1.0, 1.0)
    assert size_fit("wide", seen(mountain), lab, lo, hi) is None  # scenery is not measured
    assert size_fit("close", seen(mountain), lab, lo, hi, subject="person") == 0.0
    assert size_fit("close", [], lab, lo, hi, subject="person") is None
    assert size_fit(None, seen(full_body), lab, lo, hi) is None


def test_a_short_flash_is_judged_on_the_seconds_around_it() -> None:
    """A 133 ms window holds one analysed frame: alone it always looked steady."""
    from copycut_footage.scoring import context_stats, quality_parts

    shaky = [_frame(t, motion=40.0 if (t // 200) % 2 else 5.0) for t in range(0, 4000, 200)]
    alone = window_stats(shaky, 2000, 2133)
    around = context_stats(shaky, 2000, 2133, CFG.context_ms)
    assert alone is not None and around is not None
    assert quality_parts(alone, CFG)[2] == 1.0  # one frame: no spread to see
    assert quality_parts(around, CFG)[2] < CFG.min_quality  # the shake shows around it


def test_the_same_moment_twice_counts_as_reuse() -> None:
    from copycut_footage.assign import _overlap_fraction

    a, b = Window("x", 1000, 1133), Window("x", 1333, 1466)
    assert _overlap_fraction(a, b) == 0.0  # no shared frames ...
    assert _overlap_fraction(a, b, CFG.repeat_margin_ms) > 0.8  # ... but the same moment
    assert _overlap_fraction(a, Window("x", 9000, 9133), CFG.repeat_margin_ms) == 0.0
    assert _overlap_fraction(a, Window("y", 1000, 1133), CFG.repeat_margin_ms) == 0.0


def test_dull_shots_score_below_interesting_ones() -> None:
    from copycut_footage.describe import Description
    from copycut_footage.fit import role_fit

    def said(caption: str) -> list[Description]:
        return [Description(0, caption, [])]

    road = role_fit("any", said("A car driving down a road next to a forest."), CFG.interest_words)
    beach = role_fit("any", said("A view of a beach with clear water."), CFG.interest_words)
    assert road == 0.0 and beach == 1.0


def test_strong_reference_match_outweighs_a_generic_subject_label() -> None:
    from copycut_footage.scoring import score_window

    signature: dict[str, Any] = {}
    stage = score_window(signature, _stats(), CFG, similarity=1.0, subject=0.5)
    generic_group = score_window(signature, _stats(), CFG, similarity=0.5, subject=1.0)
    assert stage > generic_group


def test_a_nonadjacent_slot_searches_past_reused_windows_on_its_shortlist() -> None:
    used = Candidate(Window("a", 0, 1000), 0.95, _stats())
    fresh = Candidate(Window("b", 0, 1000), 0.82, _stats())
    first, later = SlotSpec("first", 1000, 0), SlotSpec("later", 1000, 3000)
    options = {"first": [used], "later": [used, fresh]}
    assert assign([first, later], options, replace(CFG, top_k=1))["later"] is fresh
