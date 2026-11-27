import torch

from copycut_analyzer import insets
from copycut_analyzer.config import AnalyzerConfig
from copycut_analyzer.insets import Box, Inset

CFG = AnalyzerConfig.load().insets
H, W = 90, 160
CELL = Box(0, 0, 53, 30)  # top-left third


def _changed(events: dict[int, list[Box]], frames: int = 40) -> torch.Tensor:
    ch = torch.zeros(frames, H, W, dtype=torch.bool)
    for f, boxes in events.items():
        for b in boxes:
            ch[f, b.y0 : b.y1, b.x0 : b.x1] = True
    return ch


def _luma(frames: int = 40) -> torch.Tensor:
    return torch.full((frames, H, W), 120.0)


def test_a_filled_rectangle_is_a_pop_and_a_ragged_or_letterboxed_one_is_not() -> None:
    ch = _changed({5: [CELL], 9: [CELL], 10: [CELL], 20: [Box(0, 20, 160, 70)]})
    ch[15, 0:30, 0:53] = torch.rand(30, 53, generator=torch.Generator().manual_seed(1)) < 0.6
    luma = _luma()
    luma[20, :20] = luma[20, 70:] = 0  # the rest of frame 20 is the bare background
    # 10: the box was already changing the frame before (motion); 15: a silhouette's share
    assert insets.pops(ch, luma, CFG) == {5: CELL, 9: CELL}


def test_a_title_changing_on_the_same_frame_does_not_blur_the_box() -> None:
    ch = _changed({5: [CELL, Box(60, 24, 100, 29)]})
    hit = insets.rect_at(ch, 5, {**CFG, "outside": 0.1})
    assert hit is not None and hit[0] == CELL


def test_an_inset_starts_after_its_washed_out_frames_and_ends_when_its_box_changes() -> None:
    row = Box(0, 30, 160, 60)
    ch = _changed({5: [row], 7: [row], 20: [row]})
    [found] = insets.spans(ch, {5: row, 7: row, 20: row}, set(), [], CFG)
    assert found == Inset(7, 20, row, (5, 7, 20))


def test_a_cut_or_panels_covering_it_end_an_inset_and_half_a_cover_does_not() -> None:
    row = Box(0, 30, 160, 60)
    left, right = Box(0, 0, 80, 90), Box(80, 0, 160, 90)
    ch = _changed({5: [row], 12: [left], 16: [right]})
    [covered] = insets.spans(ch, {5: row}, set(), [(12, left), (16, right)], CFG)
    assert (covered.start, covered.end, covered.frames) == (5, 16, (5,))
    [cut] = insets.spans(ch, {5: row}, {14}, [(12, left)], CFG)
    assert (cut.start, cut.end) == (5, 14)


def test_layout_prior_and_footage_test() -> None:
    assert insets.on_layout(CELL, W, H, CFG["snap"])
    assert insets.on_layout(Box(24, 13, 136, 77), W, H, CFG["snap"])  # centred
    assert not insets.on_layout(Box(20, 0, 55, 45), W, H, CFG["snap"])  # v26's corner panels
    assert not insets.on_layout(
        Box(0, 38, 160, 52), W, H, CFG["snap"]
    )  # a centred strip, no side margin
    luma = _luma()
    luma[:, ::2] += 40  # texture
    inset = Inset(7, 20, CELL, (5, 7))
    assert insets.is_footage(luma, inset, CFG)
    luma[4, 0:30, 0:53] = 200  # a flat bar was there before the pop
    assert not insets.is_footage(luma, inset, CFG)


def _picture(seed: int, height: int, width: int) -> torch.Tensor:
    # smooth texture: neighbouring lines differ a little, unrelated pictures a lot
    g = torch.Generator().manual_seed(seed)
    coarse = torch.rand(1, 1, height // 8 + 2, width // 8 + 2, generator=g) * 255
    return torch.nn.functional.interpolate(coarse, size=(height, width), mode="bilinear")[0, 0]


def test_a_cell_of_another_clip_has_a_border_and_a_tile_of_the_same_picture_has_none() -> None:
    base = _picture(1, 360, 640)
    assert insets.seam(base, CELL, 4, 4) < CFG["seam"]
    over = base.clone()
    over[0:120, 0:212] = _picture(2, 120, 212)
    assert insets.seam(over, CELL, 4, 4) >= CFG["seam"]


def _clip(cid: str, start: int, end: int, z: int = 0) -> dict:
    return {
        "id": cid, "type": "video_region", "startMs": start, "endMs": end, "zIndex": z,
        "geometry": {"keyframes": [{"tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1, "ease": "hold"}]},
        "slot": {"slotId": cid, "signature": {"minContinuousMs": end - start}, "source": None},
        "effects": [],
    }  # fmt: skip


def test_inset_layers_sit_over_the_clip_and_its_false_cut_is_merged() -> None:
    # 30 fps: the detector cut the base clip at frame 30, where only the inset popped
    t = {"layers": [_clip("a", 0, 1000), _clip("b", 1000, 2000), _clip("c", 2000, 3000)],
         "warnings": [{"code": "LOW_CONFIDENCE", "layerId": "b", "message": "x"}]}  # fmt: skip
    insets.add_layers(t, [Inset(31, 45, CELL, (30, 31, 45))], (W, H), 30, CFG["snap"])
    a, c, inset = t["layers"]
    assert (a["id"], a["startMs"], a["endMs"], c["id"]) == ("a", 0, 2000, "c")
    assert a["slot"]["signature"]["minContinuousMs"] == 2000
    assert (inset["id"], inset["startMs"], inset["endMs"], inset["zIndex"]) == (
        "inset_001",
        1033,
        1500,
        1,
    )
    assert inset["geometry"]["keyframes"] == [
        {"tMs": 0, "x": 0.0, "y": 0.0, "w": 0.3333, "h": 0.3333, "ease": "hold"}
    ]
    assert inset["slot"]["slotId"] == "inset_shot_001" and t["warnings"] == []


def test_find_keeps_a_bordered_cell_and_drops_a_tile_of_the_incoming_picture() -> None:
    # a dim plate and brighter incoming pictures, so every pixel of a switched area changes
    plate, other = _picture(1, 360, 640) * 0.4, _picture(2, 360, 640) * 0.4 + 150
    small = torch.nn.functional.avg_pool2d

    def reel(cell: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        grey = plate.repeat(30, 1, 1)
        grey[10:20, 0:120, 0:212] = cell
        proxy = small(grey[None], 4)[0]
        return proxy[..., None].repeat(1, 1, 1, 3).to(torch.uint8), grey

    for cell, kept in ((_picture(3, 120, 212) * 0.4 + 150, 1), (other[0:120, 0:212], 1)):
        frames, grey = reel(cell)
        found = insets.find(frames, set(), [], set(), CFG, lambda need, g=grey: g[need])
        assert len(found) == kept and (found[0].start, found[0].end, found[0].box) == (10, 20, CELL)
    # a reveal: the tile shows the incoming picture and its neighbours follow, so by the end
    # nothing borders it
    grey = plate.repeat(30, 1, 1)
    grey[10:, 0:120, 0:212] = other[0:120, 0:212]
    grey[14:, 0:120, 212:] = other[0:120, 212:]
    grey[16:, 120:, :] = other[120:, :]
    frames = small(grey[None], 4)[0][..., None].repeat(1, 1, 1, 3).to(torch.uint8)
    assert insets.find(frames, set(), [], set(), CFG, lambda need: grey[need]) == []
