import numpy as np

from copycut_analyzer import mono
from copycut_analyzer.config import AnalyzerConfig

CFG = AnalyzerConfig.load().effects
rng = np.random.default_rng(0)


def picture(colour: bool, tint: tuple[int, int, int] = (0, 0, 0)) -> np.ndarray:
    grey = rng.integers(60, 200, (24, 32, 1))
    rgb = np.repeat(grey, 3, axis=2) + np.array(tint)
    if colour:
        rgb = rgb + rng.integers(-40, 40, (24, 32, 3))
    return np.clip(rgb, 0, 255).astype(np.uint8)


def test_grey_and_tinted_grey_are_black_and_white_colour_is_not() -> None:
    assert mono.colour_spread(picture(False), CFG) < CFG["grey_spread"]
    assert mono.colour_spread(picture(False, (12, 6, -10)), CFG) < CFG["grey_spread"]
    assert mono.colour_spread(picture(True), CFG) > CFG["grey_spread"]


def test_dark_and_washed_out_frames_say_nothing() -> None:
    assert mono.colour_spread(np.full((24, 32, 3), 10, np.uint8), CFG) is None
    assert mono.colour_spread(np.full((24, 32, 3), 245, np.uint8), CFG) is None


def test_unknown_frames_take_the_nearest_state() -> None:
    assert mono._filled([None, True, None, None, False, None]) == [
        True,
        True,
        True,
        False,
        False,
        False,
    ]
