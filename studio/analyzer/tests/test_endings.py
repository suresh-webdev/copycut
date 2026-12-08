from copycut_analyzer import endings

CFG = {
    "sliver": 0.1,
    "sliver_off_centre": 0.02,
    "sliver_min_steps": 4,
    "fade_out_level": 0.35,
    "fade_out_full": 0.9,
    "fade_out_min_frames": 6,
}


def test_a_fade_keeps_the_band_but_closing_bars_do_not_count_as_one() -> None:
    light = [200.0] * 4 + [200 - 25 * i for i in range(1, 9)] + [0.0] * 2
    raw = [(0, 100)] * 10 + [(0, 40), (0, 20), None, None]
    fade = endings.fade_to_black(raw, light, CFG)
    assert fade == (3, 14)
    assert endings.hold(raw, fade)[10:13] == [(0, 100), (0, 100), None]
    closing = [(0, 100)] * 4 + [(6 * i, 100 - 6 * i) for i in range(1, 9)] + [None] * 2
    assert endings.fade_to_black(closing, light, CFG) is None


def test_the_lower_bar_hidden_by_dark_footage_mirrors_the_upper_one() -> None:
    raw = [(0, 70)] * 3 + [(10, 70), (20, 70), (30, 68), (48, 52)]
    band = [(0, 100)] * 3 + [(10, 100), (20, 100), (30, 100), (48, 100)]
    mirrored = endings.mirror_bars(band, raw, 100, CFG)
    assert mirrored == [(0, 100)] * 3 + [(10, 90), (20, 80), (30, 70), (48, 52)]
    assert endings.mirror_bars(band, [(0, 100)] * 7, 100, CFG) == band
    dark = [(0, 100)] * 5 + [(36, 64), (48, 52)]  # a dark shot, not bars travelling
    assert endings.mirror_bars(band, dark, 100, CFG) == band
