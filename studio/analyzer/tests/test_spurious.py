from __future__ import annotations

from copycut_analyzer import spurious
from copycut_analyzer.config import AnalyzerConfig
from copycut_analyzer.cuts import Pop

CFG = AnalyzerConfig.load()


def test_thirds_and_strips_that_tile_are_panels_but_a_crossing_subject_is_not() -> None:
    thirds = [Pop(40, 0, 240), Pop(52, 480, 720), Pop(64, 240, 480)]
    # strips of uneven width (the benchmark's intro), one with a dark side: they tile the frame
    strips = [Pop(105, 0, 100), Pop(110, 100, 300), Pop(116, 350, 420), Pop(121, 420, 720)]
    subject = [Pop(210, 300, 370), Pop(230, 20, 560)]  # off the layout, alone in their shot
    pops = [*thirds, *subject, *strips]
    assert spurious.layout_panels(pops, [100, 200], 720, CFG.regions) == [*thirds, *strips]
    # strips of another shot do not help to tile this one
    assert spurious.layout_panels(strips, [100, 112], 720, CFG.regions) == []
    assert spurious.layout_panels(strips[:3], [100], 720, CFG.regions) == []  # half a layout


def test_a_panel_arriving_washed_out_starts_once_and_a_wide_pop_is_a_clip_with_margins() -> None:
    pops = [Pop(30, 0, 243), Pop(32, 0, 240), Pop(40, 480, 720), Pop(60, 40, 700)]
    assert spurious.layout_panels(pops, [30, 60], 720, CFG.regions) == pops[1:]
    late = [Pop(30, 0, 240), Pop(36, 0, 240)]  # too far apart: the panel was replaced
    assert spurious.layout_panels(late, [], 720, CFG.regions) == late


def test_no_clip_lasts_one_frame() -> None:
    pops = [Pop(49, 0, 240), Pop(60, 0, 240)]
    cuts, kept = spurious.no_single_frames([20, 21, 30, 31, 32, 50, 70, 71], pops, [(70, 72)])
    # 20/21 and 30-32 are one edit each (the later frame); the pair inside the negative window
    # is effects.py's to settle
    assert cuts == [21, 32, 50, 70, 71]
    assert kept == pops[1:]  # a pop on the frame before a cut is that cut arriving


def test_a_spike_that_keeps_the_picture_and_keeps_changing_is_motion() -> None:
    change = [0.0, 0.1, 0.9, 0.1, 0.1, 0.5, 0.4, 0.1, 0.6, 0.5, 0.1, 0.6, 0.1, 0.1]
    unlike = {(2, 1), (9, 8)}  # frame pairs showing different pictures

    def alike(a: int, b: int) -> float:
        return 0.3 if (a, b) in unlike else 0.99

    # 2: a cut. 5: motion starting. 8: the picture changes on the next frame (a cut seen one
    # frame early). 11: the picture stays and the change falls straight back (a flicker)
    assert spurious.motion_not_cuts([2, 5, 8, 11], change, alike, CFG.cuts) == [2, 8]


def test_a_flicker_that_leaves_the_picture_in_place_is_not_a_cut() -> None:
    change = [0.0] * 30
    change[10], change[20] = 0.4, 0.8  # a small flicker; a change over most of the band

    def alike(a: int, b: int) -> float:
        return 0.99

    assert spurious.motion_not_cuts([10, 20], change, alike, CFG.cuts) == [20]

    def moved_on(a: int, b: int) -> float:
        return 0.2 if a - b > 1 else 0.99  # another picture a few frames either side

    assert spurious.motion_not_cuts([10], change, moved_on, CFG.cuts) == [10]
