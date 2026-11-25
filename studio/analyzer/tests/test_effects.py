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
    base = torch.rand(1, 48) * 255
    other = torch.rand(1, 48) * 255
    grid = torch.cat([base] * 4 + [255 - base] * 2 + [255 - other] * 2 + [other] * 4)
    assert effects.invert_windows(grid, 15, 0.5) == [(4, 8)]
    # a lone toggle (a cut to footage that happens to look negative) is no window
    assert effects.invert_windows(torch.cat([base] * 4 + [255 - base] * 30), 15, 0.5) == []


def test_flash_collapses_the_detector_cuts_into_one_cut_with_whips() -> None:
    # 1000 ms = 30 frames. Negative frames 28-33, the detector cut at 28 (negative on), 30
    # (the real cut, mid-whip) and 34 (negative off).
    t = {"layers": [_clip("a", 0, 933), _clip("on", 933, 1000), _clip("b", 1000, 1133),
                    _clip("off", 1133, 2000)], "warnings": []}  # fmt: skip
    sharp = [10.0] * 60
    sharp[29] = sharp[30] = 2.0  # the whip: soft around the cut
    effects.apply_flashes(t, [(28, 34)], sharp, 30, CFG)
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
    g = torch.Generator().manual_seed(0)
    return torch.stack([lv + texture * torch.randn(6, 8, generator=g) for lv in levels])


def test_a_white_flash_is_a_short_flat_bright_run_and_its_cuts_go() -> None:
    shot = _frames([60, 60, 230, 230, 60, 60], texture=0)
    shot[[0, 1, 4, 5]] += 30 * torch.rand(6, 8, generator=torch.Generator().manual_seed(1))
    flashes = effects.white_flashes(shot, 4, CFG["flash_bright"], CFG["flash_rise"], 20)
    assert flashes == [(2, 4)]
    assert effects.drop_flash_cuts([2, 4], flashes, shot, CFG["flash_same_shot"]) == []
    t: dict = {"layers": []}
    effects.add_flash_layers(t, flashes, 30, 0.85)
    assert t["layers"][0]["id"] == "flash_2" and t["layers"][0]["endMs"] == 133


def test_a_bright_textured_sky_or_a_long_white_hold_is_not_a_flash() -> None:
    sky = _frames([60, 220, 220, 60], texture=40)  # bright but textured
    assert effects.white_flashes(sky, 4, CFG["flash_bright"], CFG["flash_rise"], 20) == []
    hold = _frames([60] + [230] * 8 + [60])  # a white card, not a flash
    assert effects.white_flashes(hold, 4, CFG["flash_bright"], CFG["flash_rise"], 20) == []
