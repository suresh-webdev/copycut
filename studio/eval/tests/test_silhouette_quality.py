import pytest

from copycut_eval.silhouette_quality import measure_silhouette


def rectangle() -> list[bytearray]:
    return [bytearray([255] * 50) for _ in range(100)]


def measure(rows):
    return measure_silhouette(b"".join(rows), len(rows[0]), len(rows))


def test_solid_mask_and_substantial_open_arm_gap_do_not_flag():
    rows = rectangle()
    for row in rows[5:35]:
        row[30:50] = bytes(20)
    result = measure(rows)
    assert not result.flagged(upper_gap_limit=0.04, fragment_limit=0.08)
    assert result.fragment_share == 0
    assert not result.flagged(upper_gap_limit=0.04, fragment_limit=0.08, local_gap_limit=0.30)


def test_many_small_upper_holes_flag_without_editing_input():
    rows = rectangle()
    for y in range(0, 38, 5):
        for row in rows[y : y + 4]:
            for x in range(1, 46, 5):
                row[x : x + 4] = bytes(4)
    samples = b"".join(rows)
    result = measure_silhouette(samples, 50, 100)
    assert result.upper_gap_share > 0.04
    assert result.flagged(upper_gap_limit=0.04, fragment_limit=0.08)


def test_isolated_foreground_fragment_is_measured_separately():
    rows = [bytearray([255] * 30 + [0] * 10 + [255] * 10) for _ in range(100)]
    result = measure(rows)
    assert result.fragment_share == 0.25
    assert result.flagged(upper_gap_limit=0.04, fragment_limit=0.08)


@pytest.mark.parametrize(("pixels", "width", "height"), [(b"\0" * 4, 2, 2), (b"\xff", 2, 2)])
def test_unmeasurable_mask_rejects(pixels, width, height):
    with pytest.raises(ValueError, match=r"silhouette|dimensions"):
        measure_silhouette(pixels, width, height)


def test_local_tear_below_upper_band_can_be_flagged_explicitly():
    rows = rectangle()
    for y in range(56, 86, 5):
        for row in rows[y : y + 4]:
            for x in range(11, 41, 5):
                row[x : x + 4] = bytes(4)
    result = measure(rows)
    assert result.upper_gap_share == 0
    assert result.fragment_share == 0
    assert result.local_gap_share > 0.30
    assert not result.flagged(upper_gap_limit=0.04, fragment_limit=0.08)
    assert result.flagged(upper_gap_limit=0.04, fragment_limit=0.08, local_gap_limit=0.30)
