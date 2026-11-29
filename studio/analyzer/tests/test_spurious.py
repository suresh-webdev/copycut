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
