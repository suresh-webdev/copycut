"""Pure checks on a tracked subject matte (matte.py)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
import torch

from copycut_footage.config import MatchConfig
from copycut_footage.cutout_context import subject_height
from copycut_footage.describe import Box
from copycut_footage.matte import cut_off, matte_height, matte_ok, open_edges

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
