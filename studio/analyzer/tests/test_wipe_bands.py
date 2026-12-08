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


def _takeover(order: tuple[int, ...]) -> torch.Tensor:
    frame = torch.zeros(60, 96, dtype=torch.uint8)
    frames = [frame] * 3
    for third in order:
        frame = frame.clone()
        frame[:, 32 * third : 32 * (third + 1)] = (frame[:, 32 * third :][:, :32] + 100) % 250
        frames += [frame] * 5
    return torch.stack([*frames, *[torch.full((60, 96), 255, dtype=torch.uint8)] * 3])


def test_thirds_taken_over_in_turn_become_masked_columns() -> None:
    (run,) = wipe_bands.detect_columns(_takeover((1, 2, 0)), 30, CFG)
    assert run == wipe_bands.ColumnRun(18, ((3, 1), (8, 2), (13, 0)))
    template = {"layers": [], "warnings": []}
    wipe_bands.apply_columns(template, [run], 30)
    assert [la["mask"]["keyframes"][0]["x"] for la in template["layers"]] == [1 / 3, 2 / 3, 0]
    layers = template["layers"]
    wipe_bands.apply_columns(template, [run], 30)  # columns another path found are left alone
    assert template["layers"] == layers


def test_one_third_changing_again_is_not_a_takeover() -> None:
    assert wipe_bands.detect_columns(_takeover((1, 1, 0)), 30, CFG) == []


def test_bands_filling_outward_arrive_white_and_become_flashes() -> None:
    """v7: centre band first, then left, right, ...; each white for 3 frames before its footage."""
    h, w, slope = 170, 96, -0.5
    y = ((torch.arange(h) + 0.5) / h).view(-1, 1)
    x = ((torch.arange(w) + 0.5) / w).view(1, -1)
    u = x - slope * y
    spans = [(0.6, 0.9), (0.3, 0.6), (0.9, 1.2), (0.0, 0.3), (1.2, 1.5)]
    shown = torch.zeros(h, w, dtype=torch.uint8)
    frames = [torch.full((h, w), 200, dtype=torch.uint8)] * 3
    for number, (lo, hi) in enumerate(spans):
        band = (u >= lo) & (u < hi)
        frames += [torch.where(band, torch.tensor(240).byte(), shown)] * 3
        shown = torch.where(band, torch.tensor(80 + 15 * number).byte(), shown)
        frames += [shown] * 3
    reel = torch.stack([*frames, *[torch.full((h, w), 255, dtype=torch.uint8)] * 3])
    (run,) = wipe_bands.detect_wipes(reel, 30, CFG)
    assert [f for f, _, _ in run.bands] == [3 + 6 * i for i in range(5)]
    assert [len(f) for f in run.flashes] == [3] * 5
    template = {"layers": [], "warnings": []}
    wipe_bands.apply_wipes(template, [run], 30)
    flashes = [la for la in template["layers"] if la["type"] == "shape"]
    clips = [la for la in template["layers"] if la["type"] == "video_region"]
    assert len(flashes) == len(clips) == 5
    assert all(c["startMs"] == f["endMs"] for c, f in zip(clips, flashes, strict=True))
