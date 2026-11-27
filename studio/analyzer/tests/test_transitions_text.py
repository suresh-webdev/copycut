from __future__ import annotations

import math
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from copycut_analyzer import fonts, layout, profiles, text, transitions
from copycut_analyzer.build import Measured, build_template, ms
from copycut_analyzer.config import AnalyzerConfig
from copycut_analyzer.run import _anchor, _text_timing
from copycut_schema import check_project

CFG = AnalyzerConfig.load()
CELLS = 32 * 24


def _shot(seed: float, t: int) -> list[float]:
    """A textured frame that drifts a little every frame (camera motion)."""
    return [
        128 + 60 * math.sin(i * seed + 0.08 * t) + 30 * math.cos(i * seed * 0.37 - 0.05 * t)
        for i in range(CELLS)
    ]


def _sequence(kind: str, start: int = 20, end: int = 26, frames: int = 40) -> list[list[float]]:
    """Clip A, then clip B from `end`; frames [start, end) are the transition."""
    out = []
    for t in range(frames):
        a, b = _shot(0.31, t), _shot(0.83, t)
        if t < start:
            out.append(a)
        elif t >= end:
            out.append(b)
        elif kind == "fade":
            w = 1 - (t - start + 1) / (end - start + 1)
            out.append([w * x + (1 - w) * y for x, y in zip(a, b, strict=True)])
        elif kind == "dip":
            mid = (start + end) / 2
            gain = abs(t + 0.5 - mid) / (mid - start + 0.5)
            out.append([gain * (x if t < mid else y) for x, y in zip(a, b, strict=True)])
        else:  # hard cut at `start`
            out.append(b)
    return out


def test_a_synthetic_crossfade_is_found_with_its_duration() -> None:
    soft = transitions.soft_transition(_sequence("fade"), 23, 0, 40, CFG.transitions)
    assert soft is not None and soft.kind == "fade"
    assert abs(soft.start - 20) <= 1 and abs(soft.end - 26) <= 1


def test_a_dip_to_black_is_found() -> None:
    soft = transitions.soft_transition(_sequence("dip"), 23, 0, 40, CFG.transitions)
    assert soft is not None and soft.kind == "dip_to_black"


def test_a_hard_cut_with_camera_motion_stays_a_cut() -> None:
    assert transitions.soft_transition(_sequence("cut"), 20, 0, 40, CFG.transitions) is None


def test_a_transition_never_reaches_past_the_next_cut() -> None:
    # a fade that would need frames beyond the neighbouring boundaries is not reported
    assert transitions.soft_transition(_sequence("fade"), 23, 22, 25, CFG.transitions) is None


def test_a_measured_fade_overlaps_the_two_clips() -> None:
    frames = 60
    band: list[layout.Band | None] = [(100, 200)] * frames
    m = Measured(
        width=300, height=400, fps=30, frames=frames, band=band, episodes=[(0, frames)],
        cuts=[30], pops=[], change=[0.0] * frames, colour=[(120, 128, 128)] * frames, texts=[],
        bpm=None, beats_ms=[], soft={30: transitions.Soft("fade", 27, 33, 0.01)},
    )  # fmt: skip
    template = build_template(m, "fade", CFG.layout, CFG.mood, CFG.audio)
    assert check_project(template) == []
    first, second = (la for la in template["layers"] if la["type"] == "video_region")
    assert first["endMs"] == ms(33, 30) and second["startMs"] == ms(27, 30)
    duration = ms(33, 30) - ms(27, 30)
    assert second["presets"] == [{"name": "fade_in", "fromMs": 0, "toMs": duration}]
    assert second["tracks"]["opacity"][0] == {"tMs": 0, "v": 0}  # expanded (ADR 0003)
    assert "presets" not in first


def test_each_text_gets_its_own_timing_and_fades() -> None:
    frames = 40
    alone = [10 <= f < 20 for f in range(frames)]
    # appears at 12 with a 4-frame fade in; on footage until 30, then fades out over 4 frames
    inside = [0.0] * 12 + [50, 100, 150, 200] + [220.0] * 14 + [160, 120, 90, 70] + [10.0] * 6
    around = [0.0] * 20 + [60.0] * 20
    visible = [0.0] * 12 + [0.2] * 28
    start, end, fade_in, fade_out = _text_timing(alone, 19, inside, around, visible, CFG.text)
    assert (start, end) == (12, 30) and fade_in == 3 and fade_out == 4
    # a text that shows up later and leaves earlier keeps its own times
    inside_b = [0.0] * 15 + [220.0] * 10 + [10.0] * 15
    visible_b = [0.0] * 15 + [0.2] * 25
    start, end, *_ = _text_timing(alone, 19, inside_b, around, visible_b, CFG.text)
    assert (start, end) == (15, 25)


@pytest.mark.skipif(shutil.which("text2image") is None, reason="needs Tesseract's text2image")
def test_font_match_picks_the_font_a_text_was_drawn_with() -> None:
    cfg = {**CFG.text, "font_render_ptsize": 12}  # a 50 px em "reference"
    drawn = fonts._render(["HIMACHAL"], "Helvetica", cfg)
    if drawn is None:
        pytest.skip("Helvetica is not installed")
    boxes = [fonts._tight(drawn, b) for b in drawn.boxes]
    x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
    cover = [
        1.0 if drawn.pixels[y * drawn.width + x] < 128 else 0.0
        for y in range(y0, y1)
        for x in range(x0, x1)
    ]
    ref = fonts.RefText("HIMACHAL", x0, y0, x1, y1)
    cfg = {**CFG.text, "font_candidates": ["Georgia", "Helvetica", "Gill Sans", "Didot"]}
    (match,) = fonts.match_fonts([ref], [cover], cfg)
    assert match is not None and match.family == "Helvetica"
    assert match.tracking_em == pytest.approx(0, abs=0.03)  # drawn without extra spacing


def test_position_is_the_layout_box_centre_of_the_matched_font() -> None:
    group = text.TextGroup(100, 600, 300, 646, (30,), "#FFFFFF")  # 46 px tall ink
    font = fonts.FontMatch("Any", 0.9, 0.7, 0.3, box_dx_em=-0.05, box_dy_em=0.01)
    size_px = 46 / 0.7
    assert _anchor(group, font, 720, 1280) == {
        "x": round((200 - 0.05 * size_px) / 720, 4),
        "y": round((623 + 0.01 * size_px) / 1280, 4),
    }
    assert _anchor(group, None, 720, 1280) == {"x": round(200 / 720, 4), "y": round(623 / 1280, 4)}


def test_warm_flash_requires_a_transient_warm_peak() -> None:
    dark = (22, 128, 128)
    neutral = (82, 124, 124)
    flash = [(61, 114, 147), (133, 91, 167), (212, 93, 136)]
    colours = [dark] * 4 + flash + [neutral] * 10
    assert transitions.warm_flash_end(colours, 4, 6, 30, CFG.transitions) == 7
    unlit = [dark] * 6 + [neutral] * 11
    sustained = [dark] * 4 + [flash[-1]] * 13
    assert transitions.warm_flash_end(unlit, 4, 6, 30, CFG.transitions) is None
    assert transitions.warm_flash_end(sustained, 4, 6, 30, CFG.transitions) is None


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_frame_rgb_decodes_one_frame_not_a_copy_per_frame_before_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reel = tmp_path / "reel.mp4"
    graph = "color=c=red:s=64x36:d=1:r=30[a];color=c=blue:s=64x36:d=1:r=30[b];[a][b]concat=n=2[out]"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anullsrc", "-filter_complex", graph,
         "-map", "[out]", "-an", "-pix_fmt", "yuv420p", str(reel)],
        check=True, timeout=120,
    )  # fmt: skip
    sizes = []
    run = profiles._run

    def measured(*args: Any) -> bytes:
        sizes.append(len(run(*args)))
        return run(*args)

    monkeypatch.setattr(profiles, "_run", measured)
    rgb = profiles.frame_rgb(reel, 45, 64, 36)
    assert sizes == [64 * 36 * 3]
    assert rgb[2] > 200 > 60 > rgb[0]  # frame 45 is in the blue clip
