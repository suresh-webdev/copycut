"""Pure checks on a tracked subject matte (matte.py)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
import torch

from copycut_footage.config import MatchConfig
from copycut_footage.cutout_context import subject_height
from copycut_footage.describe import Box
from copycut_footage.matte import EdgeFilter, cut_off, matte_height, matte_ok, open_edges

RULES = MatchConfig.load().matte


def _mask(x0: int, y0: int, x1: int, y1: int, size: int = 100) -> torch.Tensor:
    m = torch.zeros(size, size, dtype=torch.bool)
    m[y0:y1, x0:x1] = True
    return m


def test_a_mask_that_looks_like_the_subject_passes() -> None:
    box = Box("person", 0.3, 0.2, 0.7, 0.95)  # 40 x 75 px of 100 x 100
    person = _mask(38, 25, 62, 95)  # inside the box, ~55% of it
    assert matte_ok([person] * 10, 0, box, RULES)


def test_a_mask_that_spills_or_jumps_is_refused() -> None:
    """The trip boat clip: SAM took sea, hull and sky; a snorkel cut-out took the waves."""
    box = Box("person", 0.3, 0.2, 0.7, 0.95)
    spill = _mask(0, 0, 100, 100)  # the whole frame
    assert not matte_ok([spill] * 10, 0, box, RULES)
    sliver = _mask(48, 50, 52, 54)  # a speck, not a person
    assert not matte_ok([sliver] * 10, 0, box, RULES)
    person = _mask(38, 25, 62, 95)
    jumping = [person] + [_mask(0, 0, 100, 100)] * 9  # good on the prompt frame only
    assert not matte_ok(jumping, 0, box, RULES)
    assert not matte_ok([torch.zeros(100, 100, dtype=torch.bool)] * 3, 0, box, RULES)


def test_subject_matte_cannot_grab_most_of_a_frame_edge() -> None:
    crowd = Box("people", 0.08, 0.82, 0.94, 1.0)
    assert not matte_ok([_mask(8, 83, 94, 100)], 0, crowd, RULES)

    person = Box("person", 0.38, 0.25, 0.62, 1.0)
    assert matte_ok([_mask(40, 28, 60, 100)], 0, person, RULES)


def test_the_real_matte_decides_how_big_the_subject_is_on_screen() -> None:
    full = {"geometry": {"keyframes": [{"tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1}]}}
    on_screen = subject_height(full, 1.0, 1.0, None)
    tall, short, empty = _mask(40, 10, 60, 90), _mask(40, 70, 60, 90), torch.zeros(100, 100)
    assert matte_height([tall, tall, short], on_screen) == pytest.approx(0.8)  # median
    assert matte_height([short, short, tall], on_screen) == pytest.approx(0.2)
    assert matte_height([empty, empty, tall], on_screen) == 0.0


def test_an_edge_the_reference_subject_runs_off_may_be_covered() -> None:
    """v26's selfie: the body leaves the bottom of the frame, in the original too."""
    selfie = [_mask(30, 40, 70, 100)] * 5  # touches the whole bottom edge between x 30-70
    box = Box("man", 0.25, 0.35, 0.75, 1.0)
    strict = replace(RULES, max_border_share=0.3)
    assert not matte_ok(selfie, 0, box, strict)
    reference = {"x": 0.33, "y": 0.0, "w": 0.47, "h": 0.997}  # measured on v26
    assert open_edges(reference) == {"top", "bottom"}
    assert matte_ok(selfie, 0, box, strict, open_edges(reference))
    assert open_edges(None) == frozenset()


def test_a_subject_cut_off_where_the_references_is_not_is_refused() -> None:
    """v26's ridge cut out only an arm holding a phone: its person ran off the left edge."""
    from copycut_footage.config import MatchConfig as Config
    from copycut_footage.cutout_context import lead_boxes
    from copycut_footage.describe import Description

    labels = Config.load().labels
    centred = {"x": 0.39, "y": 0.44, "w": 0.19, "h": 0.52}  # v26 ridge's reference subject
    cut = {"endMs": 1000, "cutout": {"subject": "person", "subjectBox": centred}}
    anchor = {"endMs": 2000, "slot": {"signature": {}}}
    arm = Box("person", 0.0, 0.4, 0.25, 1.0)
    walker = Box("man", 0.4, 0.3, 0.6, 1.0)  # cut by the bottom only: ordinary framing
    seen = Description(0, "", [arm, walker])
    assert lead_boxes(seen, cut, anchor, labels, lambda b: b) == [walker]
    assert cut_off(arm) == {"left", "bottom"}
    selfie = {"x": 0.33, "y": 0.0, "w": 0.47, "h": 0.997}  # runs off the top: a head may be cut
    cut["cutout"]["subjectBox"] = selfie
    face = Box("man", 0.3, 0.0, 0.7, 1.0)
    assert lead_boxes(Description(0, "", [face]), cut, anchor, labels, lambda b: b) == [face]


def test_a_one_frame_matte_still_holds_its_frame(tmp_path: Path) -> None:
    """v21's 33 ms white flash came out as a 622-byte WebM with no frame, and the render failed."""
    import shutil
    import subprocess

    from copycut_footage.cutout import write_alpha

    if shutil.which("ffmpeg") is None:
        pytest.skip("needs ffmpeg")
    clip = tmp_path / "c.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
         "color=c=0x30a050:s=320x180:d=2:r=30000/1001", "-pix_fmt", "yuv420p", str(clip)],
        check=True, timeout=60,
    )  # fmt: skip
    for start in range(667, 1000, 33):  # a phone's 29.97 fps resampled to the Reel's 30
        out = tmp_path / f"a{start}.webm"
        write_alpha(clip, start, start + 33, [torch.ones(90, 160, dtype=torch.bool)], 30.0, out)
        frames = subprocess.run(
            ["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0",
             "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", str(out)],
            capture_output=True, text=True, check=True, timeout=60,
        ).stdout.strip()  # fmt: skip
        assert frames == "1", start


def test_matte_frames_are_named_by_index() -> None:
    from copycut_footage.matte import frame_name

    assert [frame_name(i) for i in (0, 7, 123456)] == ["000000.png", "000007.png", "123456.png"]


def test_matte_frames_are_the_clip_at_the_output_long_side_never_larger() -> None:
    from copycut_footage.matte import matte_size

    assert matte_size(3840, 2160, 1920) == (1920, 1080)
    assert matte_size(1080, 1920, 1920) == (1080, 1920)
    assert matte_size(1280, 720, 1920) == (1280, 720)


class TestGuidedUpscale:
    """Pure maths: the mask is 4x smaller than the guide."""

    @staticmethod
    def _edge() -> EdgeFilter:
        return EdgeFilter(radius=2, eps=1e-4)

    def test_a_flat_mask_stays_flat_whatever_the_picture(self) -> None:
        from copycut_footage.matte import guided_upscale

        guide = torch.rand(64, 64, generator=torch.Generator().manual_seed(0))
        for value in (0.0, 1.0):
            out = guided_upscale(torch.full((16, 16), value), guide, self._edge())
            assert out.shape == (64, 64)
            assert torch.allclose(out, torch.full((64, 64), value), atol=1e-3)

    def test_the_edge_lands_on_the_pictures_edge_not_the_masks_grid(self) -> None:
        from copycut_footage.matte import guided_upscale

        guide = torch.zeros(64, 64)
        guide[:, 38:] = 1.0  # the subject starts at column 38: inside mask column 9 (36-39)
        mask = torch.zeros(16, 16)
        mask[:, 9:] = 1.0  # so the mask's own edge is two pixels off, at 36
        out = guided_upscale(mask, guide, self._edge())
        # a sharp step exactly where the picture's is (a faint halo is left on the mask's side)
        assert float(out[:, :38].max()) < 0.3 and float(out[:, 38:].min()) > 0.95
        plain = torch.nn.functional.interpolate(mask[None, None], size=(64, 64), mode="bilinear")
        assert float(plain[0, 0, :, 36:38].min()) > 0.5  # what a plain upscale would show there

    def test_without_an_edge_in_the_picture_it_is_a_smooth_upscale(self) -> None:
        from copycut_footage.matte import guided_upscale

        mask = torch.zeros(16, 16)
        mask[:, 8:] = 1.0
        out = guided_upscale(mask, torch.full((64, 64), 0.5), self._edge())
        assert float(out.min()) >= 0.0 and float(out.max()) <= 1.0
        assert abs(float(out.mean()) - 0.5) < 0.01
        assert bool((out[0, 1:] >= out[0, :-1] - 1e-6).all())  # one soft ramp, no ringing


def test_matte_frames_are_written_one_png_per_mask(tmp_path: Path) -> None:
    import shutil
    import subprocess

    from copycut_footage.matte import MatteError, write_matte_frames

    if shutil.which("ffmpeg") is None:
        pytest.skip("needs ffmpeg")
    clip = tmp_path / "c.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=0x30a050:s=320x180:d=1:r=30",
         "-pix_fmt", "yuv420p", str(clip)],
        check=True, timeout=60,
    )  # fmt: skip
    masks = [torch.zeros(45, 80, dtype=torch.bool) for _ in range(3)]
    for m in masks:
        m[:, 40:] = True
    out = tmp_path / "matte"
    (tmp_path / "matte").mkdir()
    (out / "000009.png").write_bytes(b"stale")  # an earlier, longer matte
    edge = EdgeFilter(radius=2, eps=1e-3)
    write_matte_frames(clip, 100, 200, masks, 30.0, out, (320, 180), edge)
    assert sorted(f.name for f in out.iterdir()) == ["000000.png", "000001.png", "000002.png"]
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=width,height,pix_fmt", "-of",
         "csv=p=0", str(out / "000001.png")],
        capture_output=True, text=True, check=True, timeout=60,
    ).stdout.strip()  # fmt: skip
    assert probe == "320,180,gray"
    with pytest.raises(MatteError):  # the clip ends before the masks do
        write_matte_frames(clip, 900, 1900, masks * 20, 30.0, out, (320, 180), edge)


def test_the_frame_before_a_shot_is_read_when_it_starts_between_two_ms(tmp_path: Path) -> None:
    import shutil
    import subprocess

    from copycut_footage.cutout import read_frames

    if shutil.which("ffmpeg") is None:
        pytest.skip("needs ffmpeg")
    clip = tmp_path / "c.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=0x30a050:s=320x180:d=1:r=24",
         "-pix_fmt", "yuv420p", str(clip)],
        check=True, timeout=60,
    )  # fmt: skip
    # a shot starting on frame 6 (250 ms): the frame before it starts at 208.33 ms, kept as 209
    assert len(read_frames(clip, 209, 250, 24.0, 160, 90)) == 1
    assert len(read_frames(clip, 250, 500, 24.0, 160, 90)) == 6
