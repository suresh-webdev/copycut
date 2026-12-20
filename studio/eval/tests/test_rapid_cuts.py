import numpy as np

from copycut_eval.rapid_cuts import H, N, W, fixture


def test_three_frame_insert_returns_to_the_actual_outgoing_frame() -> None:
    a = np.arange(N, dtype=np.uint8)[:, None] + np.zeros((N, 4), dtype=np.uint8)
    b = a + 100

    result = fixture(a, b, "insert")

    assert result[29:35, 0].tolist() == [29, 100, 101, 102, 33, 34]
    assert a[30, 0] == 30


def test_flash_on_a_cut_is_applied_only_to_the_first_incoming_frame() -> None:
    a = np.full((N, W * H * 3 // 2), 80, dtype=np.uint8)
    b = np.full_like(a, 120)

    result = fixture(a, b, "flash-cut")

    assert result[29:32, 0].tolist() == [80, 219, 120]
    assert result[29:32, -1].tolist() == [80, 127, 120]
    assert b[0, 0] == 120
