import torch

from copycut_analyzer import effects
from copycut_analyzer.config import AnalyzerConfig

CFG = AnalyzerConfig.load().effects


def _clip(cid: str, start: int, end: int) -> dict:
    return {
        "id": cid, "type": "video_region", "startMs": start, "endMs": end, "zIndex": 0,
        "geometry": {"keyframes": [{"tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1}]},
        "slot": {"slotId": cid, "signature": {"minContinuousMs": end - start}, "source": None},
        "effects": [],
    }  # fmt: skip


def test_a_negative_flash_is_a_pair_of_anti_correlated_toggles() -> None:
    gen = torch.Generator().manual_seed(0)
    base, other = torch.rand(1, 48, generator=gen) * 255, torch.rand(1, 48, generator=gen) * 255
    # v2: the outgoing clip turns negative, cuts (frame 6) and the incoming one turns back
    grid = torch.cat([base] * 4 + [255 - base] * 2 + [255 - other] * 2 + [other] * 4)
    assert effects.invert_windows(grid, [4, 6, 8], 15, 0.5, 0.6) == (
        [effects.Negative(4, 8, 6, 0, 12)],
        [],
    )
    # one frame negative inside a shot, then the next shot STARTS negative (v33's 203 / 205):
    # the cut at 8 hides next to the toggles, the long middle of the second shot is not negative
    grid = torch.cat([base] * 3 + [255 - base] + [base] * 4 + [255 - other] + [other] * 9)
    windows, hidden = effects.invert_windows(grid, [3], 15, 0.5, 0.6)
    assert hidden == [8]
    assert windows == [effects.Negative(3, 4, None, 0, 8), effects.Negative(8, 9, None, 8, 18)]
    # a lone toggle (a cut to footage that happens to look negative) is no window
    lone = torch.cat([base] * 4 + [255 - base] * 30)
    windows, _ = effects.invert_windows(lone, [4], 15, 0.5, 0.6)
    assert windows == []


def test_a_cut_on_an_effect_onset_moves_to_the_frame_where_the_footage_changes() -> None:
    gen = torch.Generator().manual_seed(0)
    base, other = torch.rand(1, 48, generator=gen) * 255, torch.rand(1, 48, generator=gen) * 255
    # v14's 70: a flash starts on the old shot (frame 4, same picture brighter), the new shot
    # arrives lit at 5 and settles at 6
    grid = torch.cat([base] * 4 + [base * 0.3 + 170] + [other * 0.3 + 170] + [other] * 4)
    assert effects.late_cuts(grid, [4], set(), 0.8, 0.6, 2) == [5]
    assert effects.late_cuts(grid, [5], set(), 0.8, 0.6, 2) == [5]  # a real cut stays
    assert effects.late_cuts(grid, [4, 5], set(), 0.8, 0.6, 2) == [4, 5]  # never across a cut
    assert effects.late_cuts(grid, [4], {4}, 0.8, 0.6, 2) == [4]  # a negative window's cut


def test_a_cut_before_a_white_out_moves_to_the_frame_where_it_clears() -> None:
    gen = torch.Generator().manual_seed(0)
    old, new = (torch.rand(1, 4, 6, generator=gen) * 200 for _ in range(2))
    white = torch.full((1, 4, 6), 248.0)
    # v25's 228: a hard grade on the old shot, one white frame, then the next shot
    lit = torch.cat([old] * 3 + [(old - 100).clamp(0, 255) * 2.3] + [white] + [new] * 3)
    assert effects.cuts_after_whiteout(lit, [3], set(), 220, 30, 1) == [5]
    assert effects.cuts_after_whiteout(lit, [3, 5], set(), 220, 30, 1) == [5]  # one cut, not two
    assert effects.cuts_after_whiteout(lit, [2], set(), 220, 30, 1) == [2]  # too far before it
    assert effects.cuts_after_whiteout(lit, [4], {4}, 220, 30, 1) == [4]
    # the pipeline calls both rules through settled_cuts
    cfg = {**CFG, "whiteout_reach": 1}
    assert effects.settled_cuts(lit.flatten(1), lit, lit, [3], set(), cfg) == [5]


def test_flash_collapses_the_detector_cuts_into_one_cut_with_whips() -> None:
    # 1000 ms = 30 frames. Negative frames 28-33, the detector cut at 28 (negative on), 30
    # (the real cut, mid-whip) and 34 (negative off).
    t = {"layers": [_clip("a", 0, 933), _clip("on", 933, 1000), _clip("b", 1000, 1133),
                    _clip("off", 1133, 2000)], "warnings": []}  # fmt: skip
    sharp = [10.0] * 60
    sharp[29] = sharp[30] = 2.0  # the whip: soft around the cut
    effects.apply_flashes(t, [effects.Negative(28, 34, 30, 0, 60)], sharp, 30, CFG)
    a, b = t["layers"]
    assert (a["id"], a["startMs"], a["endMs"]) == ("a", 0, 1000)
    assert (b["id"], b["startMs"], b["endMs"]) == ("off", 1000, 2000)
    assert a["presets"] == [  # ADR 0003 presets
        {"name": "negative", "fromMs": 933, "toMs": 1000},
        {"name": "zoom_blur_out", "fromMs": 967, "toMs": 1000},
    ]
    assert b["presets"] == [
        {"name": "negative", "fromMs": 0, "toMs": 133},
        {"name": "zoom_blur_in", "fromMs": 0, "toMs": 33},
    ]


def test_soft_run_measures_against_the_clips_either_side() -> None:
    sharp = [10.0] * 20 + [3.0, 3.0, 3.0] + [10.0] * 20
    assert effects.soft_run(sharp, 21, 6, 0.5) == (1, 2)
    assert effects.soft_run([10.0] * 40, 20, 6, 0.5) == (0, 0)


def _frames(levels: list[float], texture: float = 0.0) -> torch.Tensor:
    """One picture (the same texture every frame) at each brightness."""
    picture = texture * torch.randn(6, 9, generator=torch.Generator().manual_seed(0))
    return torch.stack([lv + picture for lv in levels])


def _find(grid: torch.Tensor) -> list[tuple[int, int, str]]:
    return [(f.start, f.end, f.unit) for f in effects.white_flashes(grid, CFG, 30)]


def test_a_white_flash_switches_on_fades_and_its_cuts_go() -> None:
    shot = _frames([60, 60, 230, 200, 60, 60], texture=10)
    flashes = effects.white_flashes(shot, CFG, 30)
    assert _find(shot) == [(2, 4, "full")]
    assert effects.drop_flash_cuts([2, 4], flashes, shot, CFG["flash_same_shot"]) == []
    t: dict = {"layers": []}
    effects.add_flash_layers(t, flashes, 30, (0.34, 0.32))
    layer = t["layers"][0]
    assert layer["id"] == "flash_2_full" and layer["endMs"] == 133
    assert layer["geometry"]["keyframes"][0]["y"] == 0.34
    assert [k["v"] for k in layer["tracks"]["opacity"]] == [0.87, 0.72]  # measured, fading


def test_a_flash_on_one_third_is_that_third() -> None:
    """v15/v18: the thirds light in turn while the others hold still."""
    shot = _frames([60] * 6)
    shot[2:4, :, 6:] = 245
    assert _find(shot) == [(2, 4, "right")]


def test_a_cut_to_a_bright_shot_a_textured_sky_or_a_white_card_is_no_flash() -> None:
    cut = _frames([60, 60, 60, 60])
    cut[2:, :, 6:] = 245
    cut[2:, :, :6] = 140  # the whole picture changed: a new shot, bright on the right
    assert _find(cut) == []
    assert _find(_frames([60, 200, 200, 60], texture=40)) == []  # a third of it below `bright`
    assert _find(_frames([60] + [230] * 8 + [60])) == []  # held: never switches off in time


def test_sharpness_in_stretches_equals_frame_by_frame() -> None:
    grey = (torch.rand(150, 24, 32, generator=torch.Generator().manual_seed(2)) * 255).byte()
    assert effects.sharpness(grey) == [effects.sharpness(g[None])[0] for g in grey]


def test_a_bar_lighting_alone_at_the_top_is_a_band_flash() -> None:
    from copycut_analyzer.config import AnalyzerConfig

    cfg = AnalyzerConfig.load().effects
    grey = torch.full((8, 40, 30), 90, dtype=torch.uint8)
    grey[3, :10] = 245  # the top quarter flashes for one frame
    grey[6, 30:] = 245  # the bottom quarter too, later
    found = effects.band_flashes(grey, cfg, 30)
    assert [(f.start, f.end, f.y0, f.y1) for f in found] == [(3, 4, 0.0, 0.25), (6, 7, 0.75, 1.0)]


def test_a_whole_picture_brightening_is_no_band_flash() -> None:
    from copycut_analyzer.config import AnalyzerConfig

    cfg = AnalyzerConfig.load().effects
    grey = torch.full((8, 40, 30), 90, dtype=torch.uint8)
    grey[3:5] = 245  # a cut to a white shot
    grey[3, 10:] = 200
    assert effects.band_flashes(grey, cfg, 30) == []


def test_luma_pulse_keeps_the_continuous_shot() -> None:
    view = torch.tensor([24, 64, 112, 168, 210], dtype=torch.float32)
    bright = (view + 36).clamp(max=255)
    dark = (view - 32).clamp(min=0)
    frames = torch.stack((view, bright, view, dark, view, view.flip(0), view.flip(0)))

    assert effects.drop_luma_pulses(frames, [1, 3, 5], set(), CFG) == [5]
    assert effects.drop_luma_pulses(frames, [1, 3, 5], {1, 4}, CFG) == [1, 3, 5]
    assert effects.drop_luma_pulses(frames, [1, 2, 5], set(), CFG) == [1, 2, 5]
