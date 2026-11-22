from copycut_analyzer.config import AnalyzerConfig
from copycut_analyzer.film_burn import Burn, add_burn_layers, compact_cuts, find_burns


def test_burn_peak_after_detected_cut_is_one_transition() -> None:
    colours = [(80, 122, 128)] * 25
    colours[11:15] = [(141, 99, 169), (206, 111, 129), (108, 114, 168), (92, 123, 128)]
    cuts = [11, 12, 13, 20]
    burns = find_burns(colours, cuts, 30, AnalyzerConfig.load().transitions)
    assert burns == [Burn(start=11, peak=12, cut=13, end=14)]
    assert compact_cuts(cuts, burns) == [13, 20]
    template: dict = {"layers": [], "warnings": []}
    add_burn_layers(template, burns, 30)
    [leak] = template["layers"]
    assert (leak["startMs"], leak["endMs"]) == (367, 467)
    assert leak["blend"] == "screen"


def test_ordinary_cut_to_a_bright_scene_does_not_make_a_burn() -> None:
    colours = [(80, 122, 128)] * 12 + [(190, 102, 148)] * 14
    assert find_burns(colours, [12], 30, AnalyzerConfig.load().transitions) == []


def test_burn_inside_two_frame_montage_keeps_the_measured_cuts() -> None:
    colours = [(80, 122, 128)] * 25
    colours[11:15] = [(141, 99, 169), (206, 111, 129), (108, 114, 168), (92, 123, 128)]
    cuts = list(range(2, 21, 2))
    burns = find_burns(colours, cuts, 30, AnalyzerConfig.load().transitions)
    assert burns == [Burn(start=12, peak=12, cut=14, end=14, preserve_cuts=True)]
    assert compact_cuts(cuts, burns) == cuts
    inset = {"keyframes": [{"tMs": 0, "x": 0, "y": 0.12, "w": 1, "h": 0.76}]}
    clip = {"type": "video_region", "startMs": 400, "endMs": 467, "geometry": inset}
    template = {"layers": [clip], "warnings": []}
    add_burn_layers(template, burns, 30)
    assert template["layers"][-1]["geometry"] == inset
