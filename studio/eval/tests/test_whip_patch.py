import numpy as np
import pytest

from copycut_eval.whip_patch import rise_span, track_patch


def example(offsets: list[int | None]) -> np.ndarray:
    rng = np.random.default_rng(48)
    frames = rng.uniform(0.10, 0.5, (len(offsets), 72, 80))
    patch = rng.uniform(0.15, 0.55, (14, 16))
    for i, dy in enumerate(offsets):
        if dy is not None:
            frames[i, 15 + dy : 29 + dy, 28:44] = patch * (1 + i * 0.10) + i * 0.03
    return frames


def test_patch_tracks_fast_rise_then_hold_over_changing_background() -> None:
    frames = example([None, 23, 10, 0, 0, 0])
    rows = track_patch(frames, 5, (28, 15, 16, 14), 0, 6, (6, 28))
    assert [r["dy"] for r in rows[1:]] == [23, 10, 0, 0, 0]
    assert all(r["correlation"] >= 0.99 for r in rows[1:])
    assert rise_span(rows, 5) == [1, 3]


@pytest.mark.parametrize("offsets", [[None, None, 0, 0, 0], [None, 25, 25, 0, 0]])
def test_a_pop_in_or_single_jump_does_not_count_as_a_rise(offsets: list[int | None]) -> None:
    rows = track_patch(example(offsets), 4, (28, 15, 16, 14), 0, 5, (6, 28))
    assert rise_span(rows, 4) is None


def test_rejects_flat_or_out_of_range_anchors() -> None:
    frames = np.ones((10, 72, 80))
    with pytest.raises(ValueError, match="no texture"):
        track_patch(frames, 5, (28, 15, 16, 14), 0, 6, (6, 28))
    with pytest.raises(ValueError, match="invalid"):
        track_patch(frames, 5, (75, 15, 16, 14), 0, 6, (6, 28))
