from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from copycut_footage.assign import Candidate, SlotSpec, assign
from copycut_footage.candidates import Window
from copycut_footage.config import MatchConfig
from copycut_footage.scoring import WindowStats, pace_fit
from copycut_footage.soundtrack import SAMPLE_RATE, analyse_samples, music_cue, read_soundtrack

CFG = MatchConfig.load()


def test_soundtrack_detects_build_and_action_accent() -> None:
    t = np.arange(2 * SAMPLE_RATE) / SAMPLE_RATE
    notes = (np.sin(2 * np.pi * 250 * t) * np.where(t < 1.2, 0.05, 0.7)).astype(np.float32)
    audio = analyse_samples(notes, CFG)
    assert any(abs(t - 1200) <= CFG.audio_hop_ms for t in audio.accents)
    quiet = music_cue({"beatsMs": [300]}, audio, 200, 450, "beat", CFG)
    loud = music_cue({"beatsMs": [300]}, audio, 1170, 1500, "beat", CFG)
    assert quiet.activity is not None and loud.activity is not None
    assert quiet.activity < loud.activity
    assert pace_fit("beat", 0.2, 1, 1, quiet.activity) > pace_fit("beat", 0.2, 1, 1, loud.activity)
    assert 300 not in quiet.accents
    assert loud.accents and loud.cut_accent is not None and loud.cut_accent > 0.8


def test_silent_audio_uses_the_templates_beat_map() -> None:
    silence = analyse_samples(np.zeros(SAMPLE_RATE, np.float32), CFG)
    cue = music_cue({"beatsMs": [500, 1000]}, silence, 450, 950, "beat", CFG)
    assert cue.activity is None
    assert cue.accents == (500,)


def test_activity_matches_between_quiet_cuts_with_room_for_accents() -> None:
    stats = WindowStats(100, 0, 0, 0, 0, 0)
    outgoing = Candidate(Window("a", 0, 500), 0.9, stats, exit_activity=0.1)
    action = Candidate(Window("b", 0, 500), 0.91, stats, entry_activity=0.9)
    calm = Candidate(Window("c", 0, 500), 0.9, stats, entry_activity=0.15)
    cut = SlotSpec("b", 500, 500, previous="a", cut_accent=0)
    options = {"a": [outgoing], "b": [action, calm]}
    assert assign([SlotSpec("a", 500), cut], options, CFG)["b"] is calm
    assert assign([SlotSpec("a", 500), replace(cut, cut_accent=1)], options, CFG)["b"] is action


def test_decode_soundtrack_respects_the_project_offset(tmp_path: Path) -> None:
    import wave

    t = np.arange(3 * SAMPLE_RATE) / SAMPLE_RATE
    notes = (np.sin(2 * np.pi * 200 * t) * 18000 * np.where(t < 1.5, 0.05, 0.7)).astype("<i2")
    path = tmp_path / "song.wav"
    with wave.open(str(path), "wb") as song:
        song.setparams((1, 2, SAMPLE_RATE, 0, "NONE", ""))
        song.writeframes(notes.tobytes())
    audio = read_soundtrack(path, 1000, 1000, CFG)
    assert len(audio.loudness_rank) == pytest.approx(1000 / CFG.audio_hop_ms, abs=1)
    assert any(abs(at - 500) <= CFG.audio_hop_ms for at in audio.accents)


def test_only_plain_beat_adjacent_cuts_move() -> None:
    from copycut_footage.soundtrack import align_plain_cuts

    geometry = {"keyframes": [{"tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1}]}
    layers = [
        {
            "type": "video_region",
            "startMs": start,
            "endMs": end,
            "geometry": geometry,
            "slot": {
                "slotId": str(start),
                "source": None,
                "signature": {"minContinuousMs": end - start},
            },
        }
        for start, end in [(0, 1000), (1000, 2000), (2000, 3000), (3000, 3100)]
    ]
    template = {
        "meta": {"fps": 30},
        "layers": layers,
        "music": {"beatsMs": [1033, 2033, 3033], "sections": [{"startMs": 2000}]},
    }
    synced = align_plain_cuts(template)["layers"]
    assert [(layer["startMs"], layer["endMs"]) for layer in synced] == [
        (0, 1033),
        (1033, 2000),
        (2000, 3000),
        (3000, 3100),
    ]
    assert layers[0]["endMs"] == 1000
    assert synced[1]["slot"]["signature"]["minContinuousMs"] == 967
