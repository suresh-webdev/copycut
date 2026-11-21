import torch

from copycut_analyzer import grid
from copycut_analyzer.config import AnalyzerConfig

CFG = AnalyzerConfig.load().grid


def test_evenly_spaced_lines_make_a_grid_and_texture_does_not() -> None:
    assert grid.even_split([180, 360, 540, 720, 900, 1080, 1260], 1440, 0.15) == 8
    assert grid.even_split([180, 360, 1000], 1440, 0.15) is None
    assert grid.line_positions(torch.tensor([0.0, 0.9, 0.95, 0.0, 0.0, 0.8]), 0.5) == [1, 5]


def _changes(switch_at: dict[int, int], frames: int, tiles: int = 4) -> torch.Tensor:
    ch = torch.full((frames, tiles), 2.0)  # quiet footage
    for tile, f in switch_at.items():
        ch[f, tile] = 40.0
    return ch


def test_tiles_switching_over_several_frames_are_a_reveal_in_that_order() -> None:
    [rv] = grid.reveals(_changes({2: 5, 0: 6, 3: 7, 1: 8}, 20), CFG)
    assert (rv.start, rv.end, rv.order, rv.repeats) == (5, 9, [2, 0, 3, 1], 0)


def test_all_tiles_on_one_frame_is_a_cut_not_a_reveal() -> None:
    assert grid.reveals(_changes({0: 5, 1: 5, 2: 5, 3: 5}, 20), CFG) == []


def test_back_to_back_reveals_split_when_every_tile_has_switched() -> None:
    ch = _changes({0: 2, 1: 3, 2: 4, 3: 5}, 20)
    for tile, f in {3: 7, 2: 8, 1: 9, 0: 10}.items():
        ch[f, tile] = 40.0
    first, second = grid.reveals(ch, CFG)
    assert (first.start, first.end, first.order) == (2, 6, [0, 1, 2, 3])
    assert (second.start, second.order) == (7, [3, 2, 1, 0])


def _clip(cid: str, start: int, end: int, z: int = 0) -> dict:
    return {
        "id": cid, "type": "video_region", "startMs": start, "endMs": end, "zIndex": z,
        "geometry": {"keyframes": [{"tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1}]},
        "slot": {"slotId": cid, "signature": {"minContinuousMs": end - start}, "source": None},
        "effects": [],
    }  # fmt: skip


def test_the_outgoing_clip_plays_on_under_the_tiles() -> None:
    # 30 fps: reveal over frames 30-45 (1000-1500 ms). The cut detector saw no cut at all (a
    # mosaic never changes most of the frame at once) but popped a tile.
    t = {"layers": [_clip("a", 0, 3000), _clip("pop", 1200, 1300, 1)], "warnings": []}
    g = grid.Grid(2, 2, "#202020", 0.0014)
    grid.apply_grid(t, g, [grid.Reveal(30, 45, [3, 0, 2, 1], 0)], 30)
    a, b, lines = t["layers"]
    assert (a["startMs"], a["endMs"], b["startMs"], b["endMs"]) == (0, 1500, 1000, 3000)
    assert b["clip"] == {"shape": "tiles", "cols": 2, "rows": 2, "order": [3, 0, 2, 1]}
    assert b["presets"] == [{"name": "reveal", "fromMs": 0, "toMs": 500}]  # ADR 0003
    assert "presets" not in a and a["effects"] == []
    assert (lines["type"], lines["fill"]) == ("shape", {
        "kind": "grid", "color": "#202020", "cols": 2, "rows": 2, "width": 0.0014})  # fmt: skip


def test_grid_uses_the_observed_tile_switch_frames() -> None:
    changes = _changes({0: 11, 2: 11, 1: 14, 3: 17}, 35)
    template = {"layers": [_clip("base", 0, 1400)], "warnings": []}
    grid.apply_grid(template, grid.Grid(2, 2, "#202020", 0.0014), grid.reveals(changes, CFG), 25)
    opening, incoming, lines = template["layers"]
    assert lines["startMs"] == 0
    assert incoming["startMs"] == 440
    assert opening["endMs"] == 720
    assert incoming["tracks"]["clipProgress"] == [
        {"tMs": 0, "v": 0.375, "ease": "hold"},
        {"tMs": 120, "v": 0.625, "ease": "hold"},
        {"tMs": 240, "v": 0.875, "ease": "hold"},
        {"tMs": 280, "v": 1, "ease": "hold"},
    ]
