import torch

from copycut_analyzer.grid import Grid, tile_changes
from copycut_analyzer.grid_collage import collage_intervals, restore_column_opening


def test_sustained_seams_identify_independent_grid_cells() -> None:
    grid = Grid(3, 3, "#000000", 0.001)
    frames = torch.full((31, 72, 72), 105, dtype=torch.uint8)
    assert collage_intervals(frames, tile_changes(frames, grid), 24) == []
    for cell in range(9):
        y, x = divmod(cell, 3)
        frames[6:23, y * 24 : (y + 1) * 24, x * 24 : (x + 1) * 24] = 200 if cell % 2 == 0 else 45
    assert collage_intervals(frames, tile_changes(frames, grid), 24) == [
        [(cell, 6, 23) for cell in range(9)]
    ]


def test_column_opening_reveals_the_same_video_in_three_steps() -> None:
    frames = torch.zeros((28, 72, 72), dtype=torch.uint8)
    for col in range(3):
        frames[4 + 4 * col :, :, 24 * col : 24 * (col + 1)] = 150
    layer = {
        "type": "video_region",
        "startMs": 333,
        "endMs": 1000,
        "slot": {"signature": {}},
    }
    restore_column_opening({"layers": [layer]}, frames, 24)
    assert layer["startMs"] == 167
    assert layer["clip"]["order"] == [0, 3, 6, 1, 4, 7, 2, 5, 8]
    assert [k["tMs"] for k in layer["tracks"]["clipProgress"]] == [0, 166, 333]
