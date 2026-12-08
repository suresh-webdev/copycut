from __future__ import annotations

import itertools
import math
import shutil
import struct
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from copycut_analyzer import audio, cuts, layout, text
from copycut_analyzer.build import (
    Measured,
    add_preset,
    build_template,
    canvas_size,
    is_preview_watermark,
    ms,
)
from copycut_analyzer.config import AnalyzerConfig
from copycut_analyzer.cuts import Pop
from copycut_analyzer.run import analyze
from copycut_schema import check_project

CFG = AnalyzerConfig.load()


def _rows(height: int, top: int, bottom: int) -> bytes:
    return bytes(255 if top <= y < bottom else 0 for y in range(height))


def test_bands_and_episodes() -> None:
    occupancy = [_rows(100, 40, 60)] * 5 + [bytes(100)] * 3 + [_rows(100, 30, 70)] * 4
    band = layout.bands(occupancy, 0.6)
    assert band[0] == (40, 60) and band[5] is None and band[8] == (30, 70)
    assert layout.episodes(band, 3) == [(0, 5), (8, 12)]
    assert layout.episodes([None, (1, 2), None], 3) == []  # a one-frame flash is ignored


def test_stable_black_bars_survive_brief_cut_bleed() -> None:
    regular = [_rows(720, 86, 634)] * 12
    wider_edges = [_rows(720, 60, 608), _rows(720, 73, 620), _rows(720, 83, 638)]
    dark = _rows(720, 90, 630)
    restored = layout.bands([*regular, *wider_edges, *regular, dark, bytes(720)], 0.6)
    assert restored == [
        *[(86, 634)] * 12, (86, 608), (86, 620), (86, 634),
        *[(86, 634)] * 12, (90, 630), None,
    ]  # fmt: skip


def test_stable_bar_repair_keeps_real_reframes_and_one_pixel_variation() -> None:
    regular = [_rows(720, 86, 634)] * 16
    for insert in ([(86, 635)], [(68, 634)] * 3, [(64, 654)]):
        occupancy = [*regular, *(_rows(720, first, last) for first, last in insert), *regular]
        assert layout.bands(occupancy, 0.6) == [*[(86, 634)] * 16, *insert, *[(86, 634)] * 16]


def test_dark_clip_does_not_shrink_the_band() -> None:
    band: list[layout.Band | None] = [(40, 60)] * 12
    for f in range(4, 8):  # a dark clip: its lower rows read as background
        band[f] = (40, 50)
    fixed = layout.fix_dark_footage(band, [(0, 4), (4, 8), (8, 12)], 6, 2, 1)
    assert fixed == [(40, 60)] * 12


def test_real_layout_moves_are_kept() -> None:
    band: list[layout.Band | None] = [(40 + f, 60 - f) for f in range(10)]  # band closing
    assert layout.fix_dark_footage(band, [(0, 10)], 6, 2, 1) == band


def test_a_few_dark_rows_in_a_still_layout_are_footage() -> None:
    """A clip whose bottom 3 rows are dark, between clips that fill the same band: the layout
    is not moving, so even this small shrink is footage, not a mask."""
    band: list[layout.Band | None] = [(40, 60)] * 4 + [(40, 57)] * 4 + [(40, 59)] * 4
    fixed = layout.fix_dark_footage(band, [(0, 4), (4, 8), (8, 12)], 6, 2, 1)
    assert all(b is not None and b[1] >= 59 for b in fixed[4:8])  # on the 60 → 59 trend


def test_the_end_of_a_band_opening_is_kept() -> None:
    """The last clip of a band opening sits a few px inside the full band. Its neighbours'
    edges differ (the band is moving), so the small shrink stays a mask."""
    opening = [(52 - f, 48 + f) for f in range(1, 9)]  # 1 px per frame, reaches (44, 56)
    band: list[layout.Band | None] = [*opening, (44, 56), (44, 56)]
    segments = [(0, 4), (4, 8), (8, 10)]
    assert layout.fix_dark_footage(band, segments, 6, 2, 1) == band


def test_simplify_keeps_corners_only() -> None:
    points = [(f, 100.0) for f in range(5)] + [(f, 100.0 - 10 * (f - 4)) for f in range(5, 9)]
    assert [f for f, _ in layout.simplify(points, 1.0)] == [0, 4, 8]


def test_band_keyframes_follow_a_stepped_close() -> None:
    band: list[layout.Band | None] = [(40, 60)] * 5 + [(40 + f, 60 - f) for f in range(1, 6)]
    keys = layout.band_keyframes(band, 0, 10, 1.0)
    assert keys[0] == (0, 40, 60) and keys[-1] == (9, 45, 55)
    assert (4, 40, 60) in keys


def test_full_cuts_are_spikes_not_motion() -> None:
    band: list[layout.Band | None] = [(0, 10)] * 12
    fraction = [0, 0.02, 0.95, 0.03, 0.6, 0.55, 0.6, 0.97, 0.02, 0.4, 0.02, 0.02]
    #                    cut         fast motion ....  cut after motion    similar-looking cut
    assert cuts.full_cuts(fraction, band, CFG.cuts) == [2, 4, 7, 9]


def test_band_appearing_is_not_a_cut() -> None:
    band: list[layout.Band | None] = [None, (0, 10), (0, 10)]
    assert cuts.full_cuts([0.0, 1.0, 0.0], band, CFG.cuts) == []


def test_two_frame_montage_recovers_cuts_after_duplicates_and_flash_frames() -> None:
    held_changes = (1.0, 0.08, 0.0, 0.95, 0.05, 0.03, 1.0, 0.05, 0.0, 0.08)
    fraction = [0.0, 0.0, *(v for change in held_changes for v in (0.98, change))]
    band = [(0, 20)] * len(fraction)
    assert cuts.full_cuts(fraction, band, CFG.cuts) == list(range(2, len(fraction), 2))


def test_a_whip_ending_on_a_cut_is_a_cut_but_a_flash_ending_is_not() -> None:
    fraction = [0.0, 0.02, 0.95, 0.97, 0.96, 1.0, 0.3, 0.3, 0.02, 0.02]
    #                      whip starts ....  cut on its last frame
    band: list[layout.Band | None] = [(0, 10)] * len(fraction)
    found = cuts.full_cuts(fraction, band, CFG.cuts)
    assert found == [2]

    def pictures(step: float, across: float) -> Callable[[int, int], float]:
        """Frame 5 against the frame before it (`step`) and against any earlier one."""
        return lambda a, b: step if (a, b) == (5, 4) else across

    assert cuts.recovered_cuts(fraction, band, found, pictures(0.1, 0.2), CFG.cuts) == [2, 5]
    for same_picture in (0.95, -0.95):  # a light flash or a negative ending on that frame
        kept = pictures(same_picture, 0.2)
        assert cuts.recovered_cuts(fraction, band, found, kept, CFG.cuts) == [2]
    # something crossed the shot: the view before the run is back
    assert cuts.recovered_cuts(fraction, band, [], pictures(0.1, 0.95), CFG.cuts) == []
    # the frame after a found cut is never a second cut
    assert cuts.recovered_cuts(fraction, band, [2, 4], pictures(0.1, 0.2), CFG.cuts) == [2, 4]


def test_a_cut_inside_a_smear_on_both_sides_and_the_spikes_of_its_transition() -> None:
    fraction = [0.0, 0.02, 0.6, 0.7, 0.8, 0.9, 0.7, 0.6, 0.3, 0.6, 0.02, 0.02]
    #           subject arrives ^    smear ..  cut  .. clearing  ^ spikes again
    band: list[layout.Band | None] = [(0, 10)] * len(fraction)
    found = cuts.full_cuts(fraction, band, CFG.cuts)
    assert found == [2, 9]

    def pictures(*unlike: int) -> Callable[[int, int], float]:
        """Each frame shows the picture of the frame before, except the `unlike` ones."""
        return lambda a, b: 0.2 if a - b == 1 and a in unlike else 0.95

    # the picture changes on 5 and holds: 5 is the cut, 2 and 9 are its transition
    assert cuts.recovered_cuts(fraction, band, found, pictures(5), CFG.cuts) == [5]
    # the smear at its strongest makes 4 unlike 3 as well: still one cut, the last
    assert cuts.recovered_cuts(fraction, band, found, pictures(4, 5), CFG.cuts) == [5]
    # a streak that already holds a found cut gets no second one
    assert cuts.recovered_cuts(fraction, band, [3], pictures(3, 4, 5), CFG.cuts) == [3]
    # the picture never changes: nothing to add, and the found cuts stay
    assert cuts.recovered_cuts(fraction, band, found, pictures(), CFG.cuts) == found
    # a quiet frame between two cuts: the first is its own event
    calm = [*fraction[:3], 0.1, *fraction[4:]]
    assert cuts.recovered_cuts(calm, band, found, pictures(5), CFG.cuts) == [2, 5]


def test_a_cadence_fills_its_empty_beats_but_scattered_cuts_do_not() -> None:
    fraction = [0.0] + [0.4, 0.5, 0.45, 0.5] * 12
    band: list[layout.Band | None] = [(0, 10)] * len(fraction)

    def other(a: int, b: int) -> float:
        return 0.5

    found = [4, 8, 12, 20, 24, 28, 40]  # every 4 frames, three beats lost in the motion
    assert cuts.recovered_cuts(fraction, band, found, other, CFG.cuts) == list(range(4, 41, 4))
    # cuts 8 frames apart over the same motion: no gap is one period of any shared rhythm
    spread = [4, 12, 20, 28, 36, 44]
    assert cuts.recovered_cuts(fraction, band, spread, other, CFG.cuts) == spread
    # the picture holds on every beat but 16 (footage that stutters)
    assert cuts.recovered_cuts(
        fraction, band, found, lambda a, b: 0.5 if a == 16 else 1.0, CFG.cuts
    ) == sorted({*found, 16})
    # cuts also found on some half-beats do not turn the other half-beats into cuts
    halves = sorted({*range(4, 41, 4), 30, 34, 38})
    assert cuts.recovered_cuts(fraction, band, halves, other, CFG.cuts) == halves
    # a still beat (nothing changed there) breaks the chain
    fraction[16] = 0.01
    assert cuts.recovered_cuts(fraction, band, found, other, CFG.cuts) == found


def test_motion_with_duplicated_frames_does_not_trigger_montage_recovery() -> None:
    for between in (0.0, 0.85):
        fraction = [0.0, 0.0, *([0.98, between] * 12)]
        assert cuts.full_cuts(fraction, [(0, 20)] * len(fraction), CFG.cuts) == [2]


def test_region_pop_is_a_rectangle_of_columns() -> None:
    width, band = 100, [(0, 50)] * 4
    still = bytes(width)
    strip = bytes(255 if 20 <= x < 40 else 0 for x in range(width))
    blob = bytes(120 if 20 <= x < 40 else 0 for x in range(width))  # only part of the height
    pops = cuts.region_pops([still, strip, blob, still], band, 50, set(), CFG.regions)
    assert pops == [Pop(1, 20, 40)]
    full = bytes([255] * width)
    assert cuts.region_pops([still, full], band, 50, {1}, CFG.regions) == []  # a cut, not a pop
    # a "cut" confined to some columns is a pop: the caller drops the cut
    assert cuts.region_pops([still, strip], band, 50, {1}, CFG.regions) == [Pop(1, 20, 40)]


def test_a_panel_pops_while_its_neighbours_keep_moving() -> None:
    # v3's split screen: every panel plays (40% of each column changes per frame); the panel at
    # columns 25-50 cuts to new footage (all of it changes, ~2.5x its usual)
    width, band = 100, [(0, 50)] * 3
    moving = bytes([100] * width)
    panel_cut = bytes(255 if 25 <= x < 50 else 100 for x in range(width))
    pops = cuts.region_pops([moving, moving, panel_cut], band, 50, set(), CFG.regions)
    assert pops == []  # 2.55x is under spike_rise: motion, not a cut
    calm = bytes([60] * width)
    panel_cut = bytes(255 if 25 <= x < 50 else 60 for x in range(width))
    pops = cuts.region_pops([calm, calm, panel_cut], band, 50, set(), CFG.regions)
    assert pops == [Pop(2, 25, 50)]


def test_snap_moves_sides_onto_boundaries() -> None:
    assert cuts.snap(Pop(5, 3, 96), [100, 240], 720, 0.08) == Pop(5, 0, 100)
    assert cuts.snap(Pop(5, 300, 400), [100], 720, 0.02) == Pop(5, 300, 400)  # nothing near


def test_boundaries_need_an_edge_on_most_rows() -> None:
    quiet = bytes(20 for _ in range(60))
    edged = bytes(230 if x in (29, 30) else 20 for x in range(60))
    assert cuts.boundaries([edged] * 5, range(5), 0.5) == [31]
    assert cuts.boundaries([quiet] * 5, range(5), 0.5) == []


def _frame_with_bars(width: int, height: int, bars: list[tuple[int, int, int, int]]) -> bytes:
    pixels = bytearray(width * height * 3)
    for x0, y0, x1, y1 in bars:
        for y in range(y0, y1):
            for x in range(x0, x1):
                pixels[(y * width + x) * 3 : (y * width + x) * 3 + 3] = b"\xff\xff\xff"
    return bytes(pixels)


def test_text_groups_split_on_wide_gaps_only() -> None:
    # line 1: three glyphs close together; line 2: two glyphs far apart (two separate texts)
    bars = [
        (10, 10, 14, 20),
        (16, 10, 20, 20),
        (22, 10, 26, 20),
        (10, 40, 14, 50),
        (80, 40, 84, 50),
    ]
    groups = text.find_groups(_frame_with_bars(100, 60, bars), 100, 60, CFG.text)
    assert [(g.x0, g.x1, g.y0, g.y1) for g in groups] == [
        (10, 26, 10, 20), (10, 14, 40, 50), (80, 84, 40, 50),
    ]  # fmt: skip
    assert groups[0].glyph_gaps == (2, 2) and groups[0].colour == "#FFFFFF"


def test_bright_footage_taller_than_a_text_line_is_not_text() -> None:
    # v3: a full-frame Reel's bright picture was read as one word 1.39x the frame height
    bars = [(10, 5, 90, 55), (10, 2, 14, 4)]  # 50 of 60 rows; the 2-row bar is a tiny text
    groups = text.find_groups(_frame_with_bars(100, 60, bars), 100, 60, CFG.text)
    assert groups == []  # rows 2..55 merge into one 53-row run: all of it is skipped


def test_text_colour_is_the_fill_not_the_soft_edges() -> None:
    """Orange glyph fill with a ring of slightly blended edge pixels just inside the core
    band: the colour is the fill, not pulled down by the edges."""
    width, height = 40, 60  # a 12-row glyph is 20% of the frame, a plausible text line
    pixels = bytearray(width * height * 3)
    for y in range(4, 16):
        for x in range(8, 30):
            edge = y in (4, 15) or x in (8, 29)
            pixels[(y * width + x) * 3 : (y * width + x) * 3 + 3] = (
                bytes((236, 120, 40)) if edge else bytes((250, 128, 40))
            )
    group = text.find_groups(bytes(pixels), width, height, CFG.text)[0]
    assert group.colour == "#FA8028"


def test_text_style_and_ocr_cleanup() -> None:
    group = text.TextGroup(0, 0, 400, 46, (30, 30, 30), "#FFFFFF")
    size_rel, spacing = text.style_of(group, 1280, CFG.text)
    assert size_rel == pytest.approx(0.0499, abs=1e-3)
    assert spacing == pytest.approx(0.35, abs=0.02)
    assert text.clean_ocr("H I M A C H A L\n") == "HIMACHAL"
    assert text.clean_ocr("  MOVING   POSTCARDS \n\n") == "MOVING POSTCARDS"
    assert text.clean_ocr("") == ""


def _click_track(
    bpm: float, seconds: float, rate: int, shift_at: float = 0, shift: float = 0
) -> bytes:
    """Clicks every beat; from `shift_at` seconds on, every click is `shift` seconds later."""
    period = rate * 60 / bpm
    clicks = [round(k * period) for k in range(int(seconds * bpm / 60) + 1)]
    clicks = [c + round(shift * rate) if c >= shift_at * rate else c for c in clicks]
    level = [0.0] * round(seconds * rate)
    for c in clicks:
        for i in range(c, min(len(level), c + 1500)):
            level[i] += 20000 * math.exp(-(i - c) / 300) * math.sin((i - c) / 3)
    return b"".join(struct.pack("<h", int(max(-32767, min(32767, v)))) for v in level)


def test_tempo_and_beats_of_a_click_track() -> None:
    rate = CFG.audio["sample_rate"]
    bpm, beats = audio.analyze_audio(_click_track(120, 8, rate), 1, rate, CFG.audio)
    assert bpm == pytest.approx(120, abs=2)
    gaps = [b - a for a, b in itertools.pairwise(beats)]
    assert len(beats) >= 14 and all(abs(g - 500) <= 25 for g in gaps)
    assert all(min(b % 500, 500 - b % 500) <= 20 for b in beats)  # on the clicks, not between
    assert audio.analyze_audio(b"", 1, rate, CFG.audio) == (None, [])
    assert audio.analyze_audio(bytes(rate * 2), 1, rate, CFG.audio) == (None, [])  # silence


def test_beats_follow_a_phase_shift() -> None:
    """The beat grid jumps 200 ms at 4 s (as at a section change): the tracker must follow
    instead of staying on the old phase, which a greedy follower does not do."""
    rate = CFG.audio["sample_rate"]
    _, beats = audio.analyze_audio(_click_track(120, 9, rate, 4.0, 0.2), 1, rate, CFG.audio)
    early = [b for b in beats if b < 3800]
    late = [b for b in beats if b > 4500]
    assert early and late
    assert all(min(b % 500, 500 - b % 500) <= 20 for b in early)
    assert all(min((b - 200) % 500, 500 - (b - 200) % 500) <= 20 for b in late)


def test_onset_curve_sees_a_quiet_high_band_hit() -> None:
    """A rise in a quiet band counts as much as one in a loud band (log energy per band)."""
    loud = [1e8] * 10
    quiet = [1.0] * 5 + [100.0] * 5
    env = audio.onset_envelope([loud, quiet], floor_db=80)
    assert max(range(10), key=lambda i: env[i]) == 5


def test_build_template_is_valid_with_strips_and_mask() -> None:
    frames = 60
    band: list[layout.Band | None] = [(100, 200)] * 30 + [(100 + f, 200 - f) for f in range(1, 31)]
    m = Measured(
        width=300, height=400, fps=30, frames=frames, band=band, episodes=[(0, frames)],
        cuts=[40], pops=[Pop(5, 0, 150), Pop(10, 150, 300)], change=[0.0] * frames,
        colour=[(120, 110, 150)] * frames, texts=[], bpm=None, beats_ms=[], soft={},
    )  # fmt: skip
    template = build_template(m, "demo", CFG.layout, CFG.mood, CFG.audio)
    assert check_project(template) == []
    clips = [la for la in template["layers"] if la["type"] == "video_region"]
    spans = [(la["startMs"], la["endMs"], la["zIndex"]) for la in clips]
    # base clip ends when the two strips cover the full width; strips run to the cut
    assert spans == [
        (0, ms(10, 30), 0), (ms(5, 30), ms(40, 30), 1), (ms(10, 30), ms(40, 30), 1),
        (ms(40, 30), ms(60, 30), 0),
    ]  # fmt: skip
    assert "mask" not in clips[0] and "mask" in clips[1]  # the band closes while strips show
    assert clips[0]["slot"]["signature"]["colorMood"] == "warm"
    assert "bpm" not in template["music"]


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_analyze_a_generated_reel(tmp_path: Path) -> None:
    """Three flat-colour clips in a band on black: the cuts and the band must come back."""
    reel = tmp_path / "reel.mp4"
    graph = (
        "color=c=0xAA3322:s=320x180:d=1:r=30[a];color=c=0x2255AA:s=320x180:d=1:r=30[b];"
        "color=c=0x33AA55:s=320x180:d=1:r=30[c];[a][b][c]concat=n=3[band];"
        "color=c=black:s=320x568:d=3:r=30[bg];[bg][band]overlay=0:194:shortest=1[out]"
    )
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anullsrc", "-filter_complex", graph,
         "-map", "[out]", "-an", "-pix_fmt", "yuv420p", str(reel)],
        check=True, timeout=120,
    )  # fmt: skip
    template = analyze(reel, "generated", CFG)
    assert check_project(template) == []
    clips = [la for la in template["layers"] if la["type"] == "video_region"]
    assert [la["startMs"] for la in clips] == [0, 1000, 2000]
    box = clips[0]["geometry"]["keyframes"][0]
    assert box["y"] == pytest.approx(194 / 568, abs=0.01)
    assert box["h"] == pytest.approx(180 / 568, abs=0.01)
    assert all("mask" not in la for la in clips)
    assert template["music"]["beatsMs"] == []


@pytest.mark.parametrize(
    ("ref", "canvas"),
    [
        ((720, 1280), (1080, 1920)),  # Reel / Short proxy
        ((1280, 720), (1920, 1080)),  # YouTube
        ((720, 720), (1080, 1080)),
        ((720, 900), (1080, 1350)),
        ((960, 720), (1440, 1080)),  # 4:3 keeps its own ratio, never forced to a preset
    ],
)
def test_canvas_keeps_reference_ratio(ref: tuple[int, int], canvas: tuple[int, int]) -> None:
    assert canvas_size(*ref) == {"width": canvas[0], "height": canvas[1]}


def test_a_track_starting_out_of_silence_is_not_an_onset() -> None:
    """Audio cut from a longer song jumps from digital silence to full level: that edit point
    must not be the strongest onset (it pulled the benchmark's intro beats ~150 ms off)."""
    silent_then_steady = [0.0] * 5 + [1e6] * 10
    env = audio.onset_envelope([silent_then_steady, silent_then_steady], floor_db=80)
    assert max(env) == 0.0
    hit = [0.0] * 5 + [1e4] * 5 + [1e6] * 5  # a real rise later on still counts
    env = audio.onset_envelope([hit, hit], floor_db=80)
    assert max(range(15), key=lambda i: env[i]) == 10


def test_start_beats_only_for_cuts_on_the_beat_grid() -> None:
    from copycut_analyzer.build import start_beats

    cfg = {"start_beat_lead_frames": 4, "start_beat_lag_frames": 1, "start_beat_min_gap": 0.5}
    beats = [0, 500, 1000, 1500, 2000]  # 120 BPM
    # 480: beat 20 ms after the cut; 1060: beat 60 ms before; 1900: 100 ms ahead; 2200: 200 ms ahead
    starts = [480, 1060, 1900]
    bounds = [0, 480, 1060, 1900, 2600]
    assert start_beats(starts, bounds, beats, 120.0, 30, cfg) == [1, None, 4]
    assert start_beats([2200], [0, 2200, 3000], beats, 120.0, 30, cfg) == [None]
    # cuts 125 ms apart (16th notes) sit on subdivisions even when one is near a beat
    fast = [875, 1000, 1125]
    assert start_beats(fast, [750, *fast, 1250], beats, 120.0, 30, cfg) == [None] * 3
    assert start_beats([480], [0, 480], beats, None, 30, cfg) == [None]


def test_a_photo_framed_on_the_background_is_an_inset() -> None:
    framed = bytes(255 if 30 <= x < 70 else 0 for x in range(100))
    full = bytes([255] * 100)
    band = [(0, 50)] * 5
    assert layout.inset_columns([framed] * 5, band, 50, range(5), 0.6, 0.02, 0.05) == (30, 70)
    assert layout.inset_columns([full] * 5, band, 50, range(5), 0.6, 0.02, 0.05) is None
    dim = bytes(80 if v == 0 else v for v in framed)  # unfilled, but footage shows in the margins
    assert layout.inset_columns([dim] * 5, band, 50, range(5), 0.6, 0.02, 0.05) is None
    # a dark frame or two inside the clip does not decide it (median over the clip)
    assert layout.inset_columns([full, framed, full], band, 50, range(3), 0.6, 0.02, 0.05) is None


def test_a_thin_band_across_the_width_is_not_an_inset() -> None:
    # v1: a band 5 rows tall in a 50-row box fills only 10% of each column, all the way across
    thin = bytes([26] * 100)
    assert layout.inset_columns([thin] * 5, [(0, 5)] * 5, 50, range(5), 0.6, 0.02, 0.05) is None


def test_repeated_frames_do_not_make_every_change_a_cut() -> None:
    # 30 fps footage in a 60 fps file: every other frame is a copy (change 0)
    fraction = [0.42, 0.0, 0.4, 0.0, 0.45, 0.0, 0.5, 0.0, 0.95, 0.0, 0.5]
    band = [(0, 10)] * len(fraction)
    assert cuts.full_cuts(fraction, band, CFG.cuts) == [8]  # only the real cut


def test_a_letter_of_a_text_being_drawn_is_not_a_text_of_its_own() -> None:
    from copycut_analyzer.run import _part_of

    title = {"text": "HIMACHAL", "startMs": 3967, "endMs": 13400,
             "position": {"x": 0.4845, "y": 0.521}, "style": {"sizeRel": 0.06}}  # fmt: skip
    letter = {"text": "A", "startMs": 5367, "endMs": 13400, "position": {"x": 0.4313, "y": 0.5101},
              "style": {"sizeRel": 0.05}}  # fmt: skip
    assert _part_of(letter, title, 720, 1280)
    elsewhere = {**letter, "position": {"x": 0.43, "y": 0.9}}
    assert not _part_of(elsewhere, title, 720, 1280)


def test_panel_needs_a_stationary_edge_during_its_own_shot() -> None:
    edge = bytes(255 if x == 49 else 0 for x in range(100))
    blank = bytes(100)
    frames = [blank] * 8 + [edge] * 8
    pop = Pop(0, 0, 50)
    assert cuts.confirm_panel(pop, frames, range(8), 100, CFG.regions) is None
    assert cuts.confirm_panel(Pop(8, 0, 50), frames, range(8, 16), 100, CFG.regions) == Pop(
        8, 0, 50
    )
    held = bytes([255] * 50 + [0] * 50)
    assert cuts.confirm_panel(pop, frames, range(8), 100, CFG.regions, held) == pop


def test_detected_fades_fit_short_shots_without_overlapping() -> None:
    layer: dict[str, Any] = {"startMs": 100, "endMs": 200}
    add_preset(layer, "fade_in", 0, 60)
    add_preset(layer, "fade_out", -20, 120)
    add_preset(layer, "fade_in", 120, 150)
    assert layer["presets"] == [
        {"name": "fade_in", "fromMs": 0, "toMs": 60},
        {"name": "fade_out", "fromMs": 60, "toMs": 100},
    ]


def test_explicit_preview_branding_is_filtered_only_in_branding_corners() -> None:
    top = {"x": 0.85, "y": 0.03}
    bottom = {"x": 0.17, "y": 0.976}
    center = {"x": 0.5, "y": 0.5}
    assert is_preview_watermark({"text": "X CapCut", "position": top})
    assert is_preview_watermark({"text": "CapCut ID:2907326024", "position": bottom})
    assert not is_preview_watermark({"text": "CapCut", "position": center})
    assert not is_preview_watermark({"text": "TRAVEL", "position": top})
