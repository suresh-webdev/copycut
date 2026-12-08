import torch

from copycut_analyzer import smears
from copycut_analyzer.config import AnalyzerConfig

CFG = AnalyzerConfig.load().smears


def shot(seed: int) -> torch.Tensor:
    torch.manual_seed(seed)
    blocks = torch.rand(1, 1, 30, 20) * 255
    return torch.nn.functional.interpolate(blocks, scale_factor=6, mode="nearest")[0, 0]


def video(frames: list[torch.Tensor]) -> torch.Tensor:
    return torch.stack(frames).round().clamp(0, 255).to(torch.uint8)


def test_a_swipe_building_into_the_cut_is_a_horizontal_motion_smear() -> None:
    first, second = shot(1), shot(2)
    ramp = [3, 6, 10, 15, 22, 30]
    frames = video(
        [first] * 14
        + [smears.draw(first, "motion", s, 0) for s in ramp]
        + [smears.draw(second, "motion", s, 0) for s in reversed(ramp)]
        + [second] * 14
    )
    [found] = smears.find(frames, [20], set(), CFG)
    assert found.cut == 20 and not found.new_cut
    assert found.out is not None and found.in_ is not None
    assert found.out[:2] == found.in_[:2] == ("motion", 0.0)
    assert found.out[2][-1] > found.out[2][0]


def test_a_soft_shot_between_sharp_ones_is_not_a_blur() -> None:
    soft = smears.draw(shot(2), "blur", 4, 0)
    frames = video([shot(1)] * 14 + [soft] * 10 + [shot(3)] * 14)
    assert smears.find(frames, [14, 24], set(), CFG) == []


def test_frames_another_effect_explains_are_left_alone() -> None:
    first = shot(1)
    ramp = [smears.draw(first, "motion", s, 0) for s in (3, 6, 10, 15, 22, 30)]
    frames = video([first] * 14 + ramp + [shot(2)] * 14)
    assert smears.find(frames, [20], set(range(10, 24)), CFG) == []


def clip(name: str, start: int, end: int) -> dict[str, object]:
    return {"id": name, "type": "video_region", "startMs": start, "endMs": end}


def test_a_blur_is_written_on_both_clips_but_not_over_a_zoom_blur() -> None:
    old, new = clip("a", 0, 1000), clip("b", 1000, 2000)
    new["presets"] = [{"name": "zoom_blur_in", "fromMs": 0, "toMs": 200}]
    side = ("radial", 0.0, (0.1, 0.3, 0.6))
    found = [smears.Smear(27, 33, 30, False, side, side)]
    smears.apply({"layers": [old, new]}, found, 30, 3.0)
    assert [k["v"] for k in old["tracks"]["radialSmear"]] == [0, 0.1, 0.3, 0.6]
    assert "tracks" not in new


def test_a_swipe_on_a_very_wide_reel_stays_within_the_format_limit() -> None:
    old, new = clip("a", 0, 1000), clip("b", 1000, 2000)
    side = ("motion", 0.0, (45.0, 45.0, 45.0))
    smears.apply({"layers": [old, new]}, [smears.Smear(27, 33, 30, False, side, None)], 30, 7.2)
    assert max(k["v"] for k in old["tracks"]["motionSmear"]) == 300


def test_splitting_a_clip_shares_its_moving_mask() -> None:
    old = clip("a", 0, 2000)
    old["geometry"] = {"keyframes": [{"tMs": 0}]}
    old["slot"] = {"slotId": "s", "signature": {}}
    old["mask"] = {"keyframes": [{"tMs": t, "x": 0, "y": 0, "w": 1, "h": h} for t, h in
                                 ((0, 1.0), (800, 1.0), (1200, 0.5))]}  # fmt: skip
    template = {"layers": [old]}
    smears.apply(template, [smears.Smear(27, 33, 30, True, None, None)], 30, 3.0)
    first, second = template["layers"]
    assert [(k["tMs"], k["h"]) for k in first["mask"]["keyframes"]] == [
        (0, 1),
        (800, 1),
        (1000, 0.75),
    ]
    assert [(k["tMs"], k["h"]) for k in second["mask"]["keyframes"]] == [(0, 0.75), (200, 0.5)]
