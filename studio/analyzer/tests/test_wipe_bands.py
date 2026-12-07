from itertools import pairwise

import pytest
import torch

from copycut_analyzer import wipe_bands
from copycut_analyzer.config import AnalyzerConfig

CFG = AnalyzerConfig.load().layout


def _reel(slope: float, edges: list[float], frames_apart: int = 4) -> torch.Tensor:
    """Bright from frame 100 down, then black, then one slanted band every `frames_apart`."""
    h, w = 170, 96
    y = ((torch.arange(h) + 0.5) / h).view(-1, 1)
    x = ((torch.arange(w) + 0.5) / w).view(1, -1)
    u = x - slope * y
    shown = torch.zeros(h, w, dtype=torch.uint8)
    frames = [torch.full((h, w), 200, dtype=torch.uint8)] * 3
    for number, (hi, lo) in enumerate(pairwise(edges)):
        shown = torch.where((u >= lo) & (u <= hi), torch.tensor(90 + 20 * number).byte(), shown)
        frames += [shown] * frames_apart
    return torch.stack([*frames, *[torch.full((h, w), 255, dtype=torch.uint8)] * 3])


@pytest.mark.parametrize(
    ("slope", "edges"),
    [(1.0, [1.0, 0.6, 0.2, -0.2, -0.6, -1.0]), (-0.6, [1.6, 1.2, 0.8, 0.4, 0.0])],
)
def test_slanted_bands_from_black_become_polygon_clips(slope: float, edges: list[float]) -> None:
    (run,) = wipe_bands.detect_wipes(_reel(slope, edges), 30, CFG)
    count = len(edges) - 1
    assert run.slope == pytest.approx(slope, abs=0.05)
    assert [f for f, _, _ in run.bands] == [3 + 4 * i for i in range(count)]
    assert run.end == 3 + 4 * count
    assert run.bands[0][2] == pytest.approx(max(edges))  # reaches the corner
    assert run.bands[-1][1] == pytest.approx(min(edges))
    template = {"layers": [], "warnings": []}
    wipe_bands.apply_wipes(template, [run], 30)
    assert [la["clip"]["shape"] for la in template["layers"]] == ["polygon"] * count


def test_columns_are_not_a_slanted_wipe() -> None:
    assert wipe_bands.detect_wipes(_reel(0.0, [1.0, 0.75, 0.5, 0.25, 0.0]), 30, CFG) == []
