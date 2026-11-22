import torch

from copycut_analyzer.config import AnalyzerConfig
from copycut_analyzer.strip_runs import StripRun, apply_runs, detect_runs

CFG = AnalyzerConfig.load().layout


def _opening() -> torch.Tensor:
    frames = torch.zeros((32, 80, 48), dtype=torch.uint8)
    for row in range(4):
        frames[2 + row * 3 : 28, row * 20 : (row + 1) * 20, :] = 60 + 20 * row
    return frames


def test_independent_strips_reveal_then_cut_in_separate_rows() -> None:
    frames = _opening()
    frames[16:28, 0:20] = 140
    frames[20:28, 20:40] = 180
    expected = StripRun(2, 28, 4, ((2, 0), (5, 1), (8, 2), (11, 3), (16, 0), (20, 1)))
    assert detect_runs(frames, 30, CFG) == [expected]
    base = {"id": "whole", "type": "video_region", "startMs": 67, "endMs": 933}
    template = {"layers": [base], "warnings": []}
    apply_runs(template, [expected], 30)
    layers = template["layers"]
    assert len(layers) == 6
    assert [la["startMs"] for la in layers if la["mask"]["keyframes"][0]["y"] == 0.25] == [167, 667]


def test_single_clip_revealed_by_strips_keeps_its_timeline() -> None:
    assert detect_runs(_opening(), 30, CFG) == []
