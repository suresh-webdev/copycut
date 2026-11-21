import torch

from copycut_analyzer.panel_intro import apply_panel_intro


def test_grid_and_three_rows_keep_independent_slots_before_the_full_frame() -> None:
    frames = torch.zeros(46, 36, 36)
    for i in range(9):
        row, col = divmod(i, 3)
        frames[3 * (i + 1) : 30, 12 * row : 12 * (row + 1), 12 * col : 12 * (col + 1)] = 80
    for row in range(3):
        frames[30 + 3 * row : 42, 12 * row : 12 * (row + 1)] = 70
    frames[42:] = 120
    base = {"id": "early", "type": "video_region", "startMs": 100}
    following = {"id": "full", "type": "video_region", "startMs": 1400}
    project = {"layers": [base, following], "warnings": []}
    assert apply_panel_intro(project, frames.flatten(1), [42], 30)
    panels = project["layers"][:-1]
    assert len(panels) == 12
    assert [p["endMs"] for p in panels] == [1000] * 9 + [1400] * 3
    assert [p["startMs"] for p in panels[-3:]] == [1000, 1100, 1200]
    assert project["layers"][-1] == following
