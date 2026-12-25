import pytest
import torch

from copycut_analyzer.build import ms
from copycut_analyzer.config import AnalyzerConfig
from copycut_analyzer.strip_runs import StripRun, apply_runs, detect_runs, merge_joining_columns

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


@pytest.mark.parametrize("reverse", [False, True])
def test_columns_merge_when_their_seams_disappear(reverse: bool) -> None:
    cfg = AnalyzerConfig.load().grid

    def sweep(levels: list[int]) -> tuple[dict, torch.Tensor]:
        grey = torch.zeros((26, 48, 80), dtype=torch.uint8)
        layers = [{"id": "base", "type": "video_region", "startMs": 0, "endMs": ms(17, 30)}]
        for index, level in enumerate(levels):
            frame = 5 + index * 4
            col = 3 - index if reverse else index
            grey[frame:, :, col * 20 : (col + 1) * 20] = level
            rect = {"tMs": 0, "x": col / 4, "y": 0, "w": 0.25, "h": 1}
            layers.append({
                "id": f"strip_{index}", "type": "video_region", "startMs": ms(frame, 30),
                "endMs": ms(25, 30), "zIndex": 1, "geometry": {"keyframes": [rect]},
            })  # fmt: skip
            if index < 2:
                layers[-1]["mask"] = {
                    "keyframes": [
                        {**rect, "h": 0.75, "ease": "hold"},
                        {**rect, "tMs": ms(13, 30) - ms(frame, 30) - 1},
                    ]
                }
        return {"layers": layers, "warnings": []}, grey

    template, grey = sweep([180] * 4)
    merge_joining_columns(template, grey, 30, cfg)
    assert [layer["id"] for layer in template["layers"]] == ["base", "strip_0"]
    keys = template["layers"][1]["mask"]["keyframes"]
    assert [(k["tMs"], k["w"], k["h"]) for k in keys] == [
        (0, 0.25, 0.75), (133, 0.5, 0.75), (266, 0.75, 1.0), (400, 1.0, 1.0),
    ]  # fmt: skip
    assert [k["x"] for k in keys] == ([0.75, 0.5, 0.25, 0] if reverse else [0] * 4)

    collage, grey = sweep([180, 65, 230, 55])
    merge_joining_columns(collage, grey, 30, cfg)
    assert len(collage["layers"]) == 5
