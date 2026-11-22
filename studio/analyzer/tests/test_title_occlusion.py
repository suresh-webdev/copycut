import pytest
import torch

from copycut_analyzer import cutouts, title_mattes
from copycut_analyzer import title_occlusion as titles
from copycut_analyzer.cutout_layout import Region


def test_foreground_must_account_for_missing_fixed_title_fill() -> None:
    frames = torch.full((6, 24, 50, 3), 42, dtype=torch.uint8)
    ink = torch.tensor([180, 6, 5], dtype=torch.uint8)
    glyphs = frames[1:5, 3:21]
    for start in (2, 14, 26, 38):
        glyphs[:, :, start : start + 7] = ink
    matte = torch.zeros((24, 50), dtype=torch.bool)
    matte[7:21, 12:27] = True
    frames[2:4, matte] = 61
    measured = titles.measure_ink(frames, 1)
    assert measured is not None and measured.colour == (180, 6, 5)
    assert titles.evidence(measured.glyph, measured.visible[2], matte).confirmed()
    assert not titles.evidence(measured.glyph, measured.visible[1], matte).confirmed()
    assert not titles.evidence(measured.glyph, measured.visible[0], matte).confirmed()
    unrelated = torch.roll(matte, 23, dims=1)
    assert not titles.evidence(measured.glyph, measured.visible[2], unrelated).confirmed()


def test_footage_and_flashes_do_not_supply_persistent_chromatic_ink() -> None:
    frames = torch.full((6, 24, 50, 3), 42, dtype=torch.uint8)
    assert titles.measure_ink(frames, 1) is None
    frames[1, 3:21, 2:48] = torch.tensor([180, 6, 5], dtype=torch.uint8)
    assert titles.measure_ink(frames, 1) is None


@pytest.mark.parametrize("occluded", [False, True])
def test_title_matte_requires_ink_evidence_before_linking_source(
    monkeypatch: pytest.MonkeyPatch, occluded: bool
) -> None:
    matte = torch.zeros((24, 50), dtype=torch.bool)
    matte[7:21, 12:27] = True
    frames = torch.full((6, 24, 50, 3), 42, dtype=torch.uint8)
    ink = torch.tensor([180, 6, 5], dtype=torch.uint8)
    for start in (2, 14, 26, 38):
        frames[:, 3:21, start : start + 7] = ink
    if occluded:
        frames[2:4, matte] = 80
        frames[4:, matte] = 110

    class FakeFlorence:
        def __init__(self, _path: object) -> None:
            pass

        def people(self, _image: torch.Tensor) -> list[list[int]]:
            return [[12, 7, 27, 21]]

    class FakeSam:
        def __init__(self, _path: object) -> None:
            pass

        def track_boxes(
            self, images: list[torch.Tensor], _index: int, _boxes: list[list[int]]
        ) -> list[torch.Tensor]:
            return [matte for _ in images]

    monkeypatch.setattr(title_mattes, "Florence", FakeFlorence)
    monkeypatch.setattr(title_mattes, "Sam2Video", FakeSam)
    title = titles.TitleSeed("title", 5, 11, (0, 0, 50, 24), (180, 6, 5))
    parents = [Region("parent", 5, 11, 0, 50, 0, frozenset())]
    found, _ = title_mattes.detect(
        frames, title, (0, 0, 50, 24), parents, 50, {"dir": "."}, cutouts.load_config()
    )
    assert [(item.start, item.end, item.slot_id, item.title_id) for item in found] == (
        [(5, 11, "parent", "title")] if occluded else []
    )
