import torch

from copycut_analyzer import tile_reveals

CFG = {"brief_line_share": 0.6, "brief_min_frames": 4, "brief_max_seconds": 2.0}


def test_lines_are_seen_and_only_brief_runs_count() -> None:
    plain = torch.full((120, 120), 200, dtype=torch.uint8)
    lined = plain.clone()
    for at in (30, 60, 90):
        lined[:, at], lined[at, :] = 0, 0
    assert tile_reveals.line_share(lined, 4, 6) > 0.9
    assert tile_reveals.line_share(plain, 4, 6) == 0
    shares = [0.0, *[0.9] * 6, 0.0, 0.9, 0.0, *[0.9] * 80, 0.0]
    assert tile_reveals.windows(shares, 30, CFG) == [(1, 7)]


def test_tiles_arrive_in_the_order_they_change() -> None:
    x = torch.arange(120).repeat(120, 1)
    before, after = x.to(torch.uint8), (x.T).to(torch.uint8)
    frames = [before.clone() for _ in range(5)] + [after]
    for f in range(2, 5):  # one more tile of a 3x3 grid on each frame
        for tile in range(f - 1):
            frames[f][0:40, tile * 40 : tile * 40 + 40] = after[0:40, tile * 40 : tile * 40 + 40]
    order, steps = tile_reveals.arrivals(torch.stack(frames), 1, 5, 3)
    assert order[:3] == [0, 1, 2]
    assert steps[:3] == ((2, 1), (3, 2), (4, 9))
