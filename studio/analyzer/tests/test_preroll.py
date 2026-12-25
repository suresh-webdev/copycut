import torch

from copycut_analyzer.config import AnalyzerConfig
from copycut_analyzer.preroll import after_preroll

CFG = AnalyzerConfig.load().effects


def _reel(preroll: bool) -> torch.Tensor:
    gen = torch.Generator().manual_seed(7)
    old = torch.randint(40, 200, (54, 96), generator=gen, dtype=torch.uint8)
    new = torch.randint(40, 200, (54, 96), generator=gen, dtype=torch.uint8)
    early = old.clone()
    early[12:42, 24:60] = new[12:42, 24:60]  # the next shot's subject over the old picture
    return torch.stack([old, old, old, early if preroll else new, early if preroll else new,
                        new, new, new])  # fmt: skip


def test_cut_moves_to_where_the_rest_follows() -> None:
    grey = _reel(preroll=True)
    assert after_preroll(grey, [3], set(), CFG) == [5]
    assert after_preroll(grey, [3, 5], set(), CFG) == [5]
    assert after_preroll(grey, [3, 5], {3}, CFG) == [3, 5]


def test_plain_cut_stays() -> None:
    assert after_preroll(_reel(preroll=False), [3], set(), CFG) == [3]
