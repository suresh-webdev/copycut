import pytest

from aurashot_exporter.timecode import exact_rate, frame_to_ms, ms_to_frame


@pytest.mark.parametrize("fps", [24, 25, 30, 60, 29.97, 59.94])
def test_roundtrip_is_frame_exact(fps: float) -> None:
    for frame in range(0, 2000, 7):
        assert ms_to_frame(frame_to_ms(frame, fps), fps) == frame


def test_known_values() -> None:
    assert ms_to_frame(625, 30) == 19  # 18.75 → 19 (beat at 96 bpm)
    assert ms_to_frame(22000, 30) == 660
    assert str(exact_rate(29.97)) == "30000/1001"


def test_negative_rejected() -> None:
    with pytest.raises(ValueError):
        ms_to_frame(-1, 30)
