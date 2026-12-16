import numpy as np

from copycut_eval.reference_rises import motion_onset, subject_lead_proposals, verdict


def test_motion_onset_moves_in_from_bottom_and_rejects_flash():
    frames = np.full((25, 64, 16, 3), 0.25, dtype=np.float32)
    for i in range(8, 16):
        height = (1 + (i - 8) // 2) * 8
        frames[i, -height:] = 0.55 if i % 2 else 0.85
    assert motion_onset(frames, 15, "up") == 8
    assert motion_onset(frames, 15, "down") is None
    frames[8:16:2, :32] = 0.8
    assert motion_onset(frames, 15, "up") is None


def test_full_frame_cut_without_lead_is_not_a_subject_rise():
    frames = np.full((24, 64, 16, 3), 0.25, dtype=np.float32)
    frames[12:] = 0.75
    assert subject_lead_proposals(frames) == []


def test_motion_fit_must_beat_stationary_plate():
    fit = {
        "params": [[0, 0, 0, 0, dy] for dy in (0.21, 0.13, 0.0)],
        "baseline": 0.12,
        "fitted": 0.04,
    }
    assert verdict(fit, 0.045) == "moving_rise"
    assert verdict(fit, 0.041) == "stationary_plate_comparable"
    assert verdict({**fit, "fitted": 0.11}, 0.18) == "weak_translation"
