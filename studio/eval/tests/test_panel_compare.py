from copycut_eval.panel_compare import compare_panels, match_panels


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


def test_tolerant_matching_forgives_a_frame_and_a_pixel_but_not_a_wrong_region() -> None:
    def region(start: int, end: int, x: float, w: float = 0.5) -> dict:
        box = {"tMs": 0, "x": x, "y": 0, "w": w, "h": 1}
        return {"type": "video_region", "startMs": start, "endMs": end,
                "geometry": {"keyframes": [box]}}  # fmt: skip

    key = {"meta": {"fps": 30}, "layers": [region(200, 1200, 0), region(200, 1200, 0.5)]}
    near = {**key, "layers": [region(233, 1167, 0.002, 0.497), region(300, 1200, 0.5)]}
    assert compare_panels(key, near)["matched"] == 0
    result = match_panels(key, near)
    assert (result["matched"], result["recall"]) == (1, 0.5)  # the 3-frame-late one misses
    twice = {**key, "layers": [region(200, 1200, 0)]}
    assert match_panels(key, twice)["matched"] == 1  # one automatic region matches once
