import json
from pathlib import Path

import pytest

from copycut_footage.candidates import Shot, Window, candidate_windows
from copycut_footage.config import MatchConfig
from copycut_footage.describe import Description
from copycut_footage.features import FrameFeat
from copycut_footage.selection import build_candidates


def test_windows_stay_inside_one_shot() -> None:
    shots = [Shot("a", 0, 5000), Shot("a", 5000, 6000), Shot("b", 0, 3000)]
    wins = list(candidate_windows(shots, slot_len_ms=2000, step_ms=500))
    for w in wins:
        assert any(
            s.asset_id == w.asset_id and s.start_ms <= w.in_ms and w.out_ms <= s.end_ms
            for s in shots
        )
    # the 1 s shot can never host a 2 s slot
    assert not any(5000 <= w.in_ms < 6000 and w.asset_id == "a" for w in wins)


def test_last_window_flush_to_end() -> None:
    wins = list(candidate_windows([Shot("a", 0, 2300)], 2000, 200))
    assert wins[-1] == Window("a", 300, 2300)


def test_handles_respected() -> None:
    wins = list(candidate_windows([Shot("a", 0, 3000)], 2000, 100, handle_ms=250))
    assert min(w.in_ms for w in wins) == 250
    assert max(w.out_ms for w in wins) == 2750


@pytest.mark.parametrize(("length", "step"), [(0, 100), (100, 0)])
def test_bad_args(length: int, step: int) -> None:
    with pytest.raises(ValueError):
        list(candidate_windows([Shot("a", 0, 1000)], length, step))


def test_required_headlights_cannot_be_borrowed_from_another_shot() -> None:
    repo = Path(__file__).resolve().parents[3]
    v19 = json.loads((repo / "templates/travel_v19.json").read_text())
    headlight = next(layer for layer in v19["layers"] if layer["id"] == "offroad_headlights")
    headlight["slot"]["signature"]["requiredDetails"] = ["headlight", "headlights"]
    v19["layers"] = [headlight]
    frames = {
        "a": [
            FrameFeat(t_ms=t, luma=120, sat=50, warmth=0, blur=2, motion=0.5, scene=0)
            for t in range(0, 4000, 100)
        ]
    }
    shots = [Shot("a", 0, 2000), Shot("a", 2000, 4000)]
    _, candidates = build_candidates(
        v19,
        shots,
        frames,
        MatchConfig.load(),
        descriptions={"a": [Description(1900, "Headlights", [])]},
        aspects={"a": 4 / 3},
    )
    winners = candidates[headlight["slot"]["slotId"]]
    assert winners and all(option.window.out_ms <= 2000 for option in winners)
