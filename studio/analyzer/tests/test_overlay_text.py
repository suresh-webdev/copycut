import pytest
import torch

from copycut_analyzer import overlay_text as o
from copycut_analyzer import text
from copycut_analyzer.config import AnalyzerConfig

CFG = AnalyzerConfig.load()


def _tsv(*words: tuple[str, float]) -> str:
    head = "level\tpage\tblock\tpar\tline\tword\tleft\ttop\twidth\theight\tconf\ttext"
    rows = [f"5\t1\t1\t1\t1\t{i}\t0\t0\t9\t9\t{c}\t{w}" for i, (w, c) in enumerate(words)]
    return "\n".join([head, "1\t1\t0\t0\t0\t0\t0\t0\t9\t9\t-1\t", *rows])


def test_ocr_keeps_the_whole_line_and_its_mean_confidence() -> None:
    assert o.ocr_words(_tsv(("MariMari", 36.0), ("Village", 96.0))) == ("MariMari Village", 66.0)


def test_ocr_rejects_texture_read_as_marks_or_short_bits() -> None:
    assert o.ocr_words(_tsv(("|", 90.0), ("\\.", 90.0))) is None
    assert o.ocr_words(_tsv()) is None
    assert o.ocr_words(_tsv(("4", 95.0))) is None  # v23: a number plate held in frame


def test_spans_bridge_short_gaps_and_unknown_frames_and_drop_blips() -> None:
    states = [1, 1, 0, 1, 1, -1, -1, -1, -1, 1, 0, 0, 0, 0, 0, 1]
    assert o.spans(states, bridge=2, min_frames=2) == [(0, 10)]
    assert o.spans([1, 0, 0, 0, 1, 1, 1], bridge=1, min_frames=2) == [(4, 7)]


def _found(
    box: tuple[int, int, int, int], words: str, start: int, end: int, conf: float
) -> o.Found:
    g = text.TextGroup(*box, (), "#FFFFFF")
    return o.Found(g, g, words, start, end, b"", 1, conf)


def test_one_text_seen_in_pieces_is_one_layer_with_the_best_reading() -> None:
    label = (71, 58, 367, 111)
    pieces = [
        _found(label, "MariMari Village", 30, 600, 70.0),
        _found(label, "MariMari Vilage", 80, 90, 75.0),
        _found((76, 64, 363, 107), "lari Village", 100, 700, 90.0),  # worse read, same place
        _found(label, "MariMari Village", 650, 750, 70.0),
    ]
    [one] = o.distinct(pieces)
    assert (one.words, one.start, one.end) == ("MariMari Village", 30, 750)


def test_same_words_later_and_new_words_in_place_stay_apart() -> None:
    title = _found((131, 416, 1312, 612), "MariMari Village", 0, 58, 60.0)
    words = "The People of Mari Mari Cultural Village"
    heading = _found((141, 408, 1306, 487), words, 621, 781, 60.0)
    a = _found((500, 500, 700, 560), "ACCIDENT", 100, 110, 80.0)
    b = _found((520, 500, 680, 560), "CUZ", 110, 120, 80.0)  # replaces it: no time overlap
    assert len(o.distinct([title, heading, a, b])) == 4


def _rgb(width: int, height: int, bars: list[tuple[int, int, int, int]]) -> bytes:
    px = torch.zeros(height, width, 3, dtype=torch.uint8)
    for x0, y0, x1, y1 in bars:
        px[y0:y1, x0:x1] = 255
    return bytes(px.flatten().tolist())


def test_lines_split_even_where_a_descender_reaches_the_next_line() -> None:
    # line 1: three letters 20 rows tall, the last with a descender down to row 44;
    # line 2 (rows 42-56) starts before the descender ends, further left (v2: "Malaysia" under
    # the g of "Village")
    bars = [(30, 10, 40, 30), (44, 10, 54, 30), (58, 10, 68, 30), (64, 30, 68, 44),
            (2, 42, 8, 56), (11, 42, 17, 56)]  # fmt: skip
    cfg = {**CFG.overlay_text, "ink_luma": CFG.text["ink_luma"], "min_shape_cells": 1}
    lines = o.line_masks(_rgb(96, 64, bars), 96, 64, cfg)
    boxes = [
        [(g.x0, g.y0, g.x1, g.y1) for g in text.find_groups(line, 96, 64, CFG.text, 1080)]
        for line in lines
    ]
    assert boxes == [[(30, 10, 68, 44)], [(2, 42, 17, 56)]]


def test_held_frame_keeps_what_stays_put_while_footage_changes() -> None:
    frames = torch.randint(0, 256, (10, 4, 6, 3), dtype=torch.uint8)
    frames[:, 1:3, 1:5] = 250  # the "text"
    frames[0, 1:3, 1:5] = 0  # it appears one frame late
    held = torch.frombuffer(bytearray(o.held_frame(frames, 12, 0.6)), dtype=torch.uint8)
    held = held.view(4, 6, 3)
    assert bool((held[1:3, 1:5] == 250).all())
    assert int((held.sum(-1) > 0).sum()) <= 8 + 2  # random footage is (almost) never held


def test_link_tracks_drops_thin_and_brief_pieces() -> None:
    cells = torch.zeros(10, 8, 12, dtype=torch.bool)
    cells[2:8, 3, 2:9] = True  # a wide line held for 6 windows
    cells[2:8, 0:6, 11] = True  # a strip's vertical edge
    cells[5, 6, 0:6] = True  # a one-window coincidence
    cfg = {**CFG.overlay_text, "min_cells_wide": 4, "min_aspect": 1.5, "min_windows": 3}
    assert o.link_tracks(cells, 6, cfg) == [o.Track(2, 3, 9, 4, 2, 13)]


def test_font_candidate_names_give_css_family_and_weight() -> None:
    from copycut_analyzer.fonts import css_font

    assert css_font("Helvetica Neue Bold") == ("Helvetica Neue", 700)
    assert css_font("Avenir Next Demi Bold") == ("Avenir Next", 600)
    assert css_font("Gill Sans") == ("Gill Sans", 400)


def test_stable_cells_in_stretches_equal_the_whole_reel_at_once() -> None:
    grey = (torch.rand(130, 32, 48, generator=torch.Generator().manual_seed(3)) * 255).byte()
    grey[:, 8:24, 20] = 255  # a held stroke over the changing picture
    cfg = CFG.overlay_text
    whole = o._stable_cells(grey, 6, cfg)
    assert whole.any() and not whole.all()
    assert torch.equal(o.stable_cells(grey, 6, cfg), whole)
    assert o.stable_cells(grey[:6], 6, cfg).shape[0] == 1


def test_held_frame_and_text_states_a_piece_at_a_time_equal_the_whole(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rnd = torch.Generator().manual_seed(5)
    frames = (torch.rand(40, 12, 16, 3, generator=rnd) * 255).byte()
    frames[:, 3:9, 4:12] = torch.tensor([250, 40, 40], dtype=torch.uint8)  # held red text
    frames[::7, 3:9, 4:12] = 0
    glyph = torch.zeros(12, 16, dtype=torch.bool)
    glyph[3:9, 4:12] = True
    ink = torch.tensor([250.0, 40.0, 40.0])
    cfg = CFG.overlay_text
    whole = o.held_frame(frames, 12, 0.6), o.text_states(frames, glyph, ink, cfg)
    assert any(whole[0]) and set(whole[1]) == {0, 1}
    monkeypatch.setattr(o, "VALUES_AT_ONCE", 40 * 16 * 3 * 5)  # 5 rows, 3 frames at once
    assert (o.held_frame(frames, 12, 0.6), o.text_states(frames, glyph, ink, cfg)) == whole


def test_marks_and_unsure_words_are_left_out_of_a_bare_background_reading() -> None:
    header = "level\tpage\tblock\tpar\tline\tword\tleft\ttop\twidth\theight\tconf\ttext"
    rows = [(">>", 57, 0), ("Konkan", 83, 100), ("-:", 21, 400)]
    tsv = "\n".join([header, *(f"5\t1\t1\t1\t1\t1\t{x}\t0\t200\t40\t{c}\t{w}" for w, c, x in rows)])
    assert text.sure_words(tsv, 60) == ("Konkan", 83.0, (100, 300))
    assert text.sure_words(tsv.replace("Konkan", "4"), 60) is None
