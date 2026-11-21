from copycut_eval.panel_compare import compare_panels


def test_simultaneous_but_different_panels_match_only_their_own_box() -> None:
    def region(x: float) -> dict:
        return {
            "type": "video_region",
            "startMs": 200,
            "endMs": 1200,
            "geometry": {"keyframes": [{"tMs": 0, "x": x, "y": 0, "w": 0.5, "h": 1}]},
        }

    key = {"meta": {"fps": 30}, "layers": [region(0), region(0.5)]}
    auto = {**key, "layers": [region(0.5), region(0.5)]}
    assert compare_panels(key, auto) == {
        "expected": 2,
        "found": 2,
        "matched": 1,
        "recall": 0.5,
        "precision": 0.5,
    }
