import numpy as np
import pytest

from copycut_eval.whip_rises import whip_rises


def clip(mode: str) -> np.ndarray:
    rng = np.random.default_rng(37)
    old = rng.uniform(0.14, 0.45, (64, 38))
    new = rng.uniform(0.10, 0.62, (64, 38))
    frames = np.repeat(old[None], 65, axis=0)
    frames[23:25] += 0.20
    distractor = rng.uniform(0.12, 0.55, (64, 38))
    if mode in ("rise", "reverse", "distractor"):
        for f, dy in enumerate([28, 17, 10, 5, 2, 2], 25):
            if mode == "reverse":
                dy = 30 - dy
            hi = min(45, 64 - dy)
            source = new if mode != "distractor" else distractor
            frames[f, 15 + dy : hi + dy, 12:-12] = source[15:hi, 12:-12] * 1.25 + 0.12
    if mode in ("cut", "flash"):
        frames[37:] = new if mode == "cut" else old
    else:
        for f in range(31, 37):
            frames[f] = np.roll(old, (f - 30) * 4, axis=0) * 0.8
            frames[f, 15:45, 12:-12] = new[15:45, 12:-12]
        frames[37:] = new
    return np.repeat(frames[:, :, :, None], 3, axis=3).astype(np.float32)


def test_track_is_independent_of_flash_and_background_whip():
    [lead] = whip_rises(clip("rise"))
    assert (lead["firstMatched"], lead["backgroundChange"], lead["settled"]) == (25, 31, 37)
    assert lead["shifts"] == [28, 17, 10, 5, 2, 2]


@pytest.mark.parametrize("mode", ["cut", "flash", "reverse", "distractor", "whip"])
def test_no_rise_is_reported_without_one_matching_upward_track(mode: str):
    assert whip_rises(clip(mode)) == []
