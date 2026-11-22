"""Layout footprints for separating independent panel switches from subject mattes."""

from dataclasses import dataclass

import torch


@dataclass(frozen=True, slots=True)
class Region:
    """A footage layer on the proxy: pixel columns, normalized rows, and frame span."""

    slot_id: str
    start: int
    end: int
    x0: int
    x1: int
    z: int
    closed: frozenset[int]  # frames where its mask is not fully open (band animating)
    y0: float = 0.0
    y1: float = 1.0
    grid: tuple[int, int] | None = None

    def is_panel(self) -> bool:
        return self.y0 > 0 or self.y1 < 1

    def footprint(self, height: int, width: int) -> torch.Tensor:
        columns = _axis(width, self.x0, self.x1)
        rows = _axis(height, round(height * self.y0), round(height * self.y1))
        return rows[:, None] & columns[None, :]


def _axis(size: int, start: int, end: int) -> torch.Tensor:
    positions = torch.arange(size)
    return (positions >= start) & (positions < end)


def grid_cells(height: int, width: int, cols: int, rows: int) -> list[torch.Tensor]:
    columns = [_axis(width, round(c * width / cols), round((c + 1) * width / cols))
               for c in range(cols)]  # fmt: skip
    bands = [_axis(height, round(r * height / rows), round((r + 1) * height / rows))
             for r in range(rows)]  # fmt: skip
    return [band[:, None] & column[None, :] for band in bands for column in columns]
