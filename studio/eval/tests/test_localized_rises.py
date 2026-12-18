"""A small moving subject should not be averaged away by the still background."""

import numpy as np

from copycut_eval.localized_rises import localized_rises


def clip(motion: str) -> np.ndarray:
    rng = np.random.default_rng(9)
    old = rng.uniform(0.21, 0.25, (64, 38, 3))
    new = rng.uniform(0.52, 0.98, (64, 38, 3))
    frames = np.repeat(old[None], 58, axis=0)
    for frame in range(25, 32):
        shift = 6 * (32 - frame)
        if motion == "reverse":
            shift = 6 * (frame - 24)
        if motion in ("up", "reverse"):
            top, bottom = 20 + shift, min(64, 51 + shift)
            frames[frame, top:bottom, 15:23] = new[20 : bottom - shift, 15:23]
        elif motion == "unrelated":
            top, bottom = 20 + shift, min(64, 51 + shift)
            frames[frame, top:bottom, 15:23] = 0.4
    frames[32:38] = new * 0.87
    frames[38:] = new
    return frames.astype(np.float32)


def test_local_subject_matches_incoming_shot_before_the_cut():
    results = localized_rises(clip("up"))
    assert len(results) == 1
    result = results[0]
    assert (result["firstVisible"], result["cut"], result["settled"]) == (25, 32, 38)
    assert result["shifts"] == [42, 36, 30, 24, 18, 12, 6]


def test_plain_cut_reverse_motion_and_unrelated_shape_are_not_rises():
    for negative in ("cut", "reverse", "unrelated"):
        assert localized_rises(clip(negative)) == []


def test_eased_rise_is_accepted_but_a_single_large_jump_is_not():
    for shifts, expected in (
        ([42, 39, 34, 26, 16, 7, 3], True),
        ([42, 32, 23, 15, 9, 5, 2], True),
        ([42, 41, 40, 39, 16, 8, 4], False),
    ):
        frames = clip("cut")
        for frame, shift in enumerate(shifts, 25):
            top, bottom = 20 + shift, min(64, 51 + shift)
            frames[frame, top:bottom, 15:23] = frames[-1, 20 : bottom - shift, 15:23]
        results = localized_rises(frames)
        if expected:
            assert len(results) == 1
            result = results[0]
            assert (result["firstVisible"], result["cut"], result["settled"]) == (25, 32, 38)
            assert result["shifts"] == shifts
        else:
            assert results == []
