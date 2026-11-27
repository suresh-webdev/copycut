from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
import torch

from copycut_analyzer import cutout_mattes, cutouts
from copycut_analyzer.cutouts import Cutout, Fade, Region
from copycut_schema import validate_project
from copycut_schema.presets import expand_presets

REPO = Path(__file__).resolve().parents[3]
CFG = cutouts.load_config()
H, W = 24, 32
SUBJECT = (slice(6, 18), slice(12, 20))  # rows, columns of the synthetic subject


def _plain(t: int, colour: tuple[int, int, int]) -> torch.Tensor:
    return torch.tensor(colour, dtype=torch.uint8).expand(t, H, W, 3).clone()


def _region(slot: str, start: int, end: int, x0: int = 0, x1: int = W, z: int = 0) -> Region:
    return Region(slot_id=slot, start=start, end=end, x0=x0, x1=x1, z=z, closed=frozenset())


def _area() -> torch.Tensor:
    area = torch.zeros(H, W, dtype=torch.bool)
    area[SUBJECT] = True
    return area


def test_hold_over_continues_its_clip() -> None:
    # clip A (0-10) shows a subject; clip B cuts in at 10 but the subject stays until 15
    frames = torch.cat([_plain(10, (40, 60, 80)), _plain(30, (150, 90, 30))])
    frames[:15][(slice(None), *SUBJECT)] = torch.tensor([200, 30, 30], dtype=torch.uint8)
    regions = [_region("a", 0, 10), _region("b", 10, 40)]
    found = cutouts.detect(frames, regions, CFG)
    assert [(c.start, c.end, c.continues, c.flash) for c in found] == [(10, 15, "a", None)]
    assert bool(found[0].seed[SUBJECT].all()) and found[0].seed_frame == 14


@pytest.mark.parametrize("changes_behind_subject", [False, True])
def test_hold_over_ending_at_a_detected_cut(changes_behind_subject: bool) -> None:
    frames = torch.cat([_plain(10, (40, 60, 80)), _plain(30, (150, 90, 30))])
    frames[:15][(slice(None), *SUBJECT)] = torch.tensor([200, 30, 30], dtype=torch.uint8)
    if changes_behind_subject:
        frames[15:] = 255
    regions = [_region("a", 0, 10), _region("b", 10, 15), _region("c", 15, 40)]
    found = cutouts.detect(frames, regions, CFG)
    if changes_behind_subject:
        assert found == []
    else:
        assert [(c.start, c.end, c.continues, c.seed_frame) for c in found] == [(10, 15, "a", 14)]


def test_pre_roll_continues_the_incoming_clip() -> None:
    # the subject of clip B (from 20) is already on screen from frame 14, over clip A
    frames = torch.cat([_plain(20, (40, 60, 80)), _plain(20, (150, 90, 30))])
    frames[14:][(slice(None), *SUBJECT)] = torch.tensor([20, 200, 40], dtype=torch.uint8)
    regions = [_region("a", 0, 20), _region("b", 20, 40)]
    found = cutouts.detect(frames, regions, CFG)
    assert [(c.start, c.end, c.continues) for c in found] == [(14, 20, "b")]


def test_pre_roll_of_other_footage_has_no_link() -> None:
    frames = torch.cat([_plain(20, (40, 60, 80)), _plain(20, (150, 90, 30))])
    frames[14:20][(slice(None), *SUBJECT)] = torch.tensor([20, 200, 40], dtype=torch.uint8)
    found = cutouts.detect(frames, [_region("a", 0, 20), _region("b", 20, 40)], CFG)
    assert [(c.start, c.end, c.continues) for c in found] == [(14, 20, None)]


def test_motion_before_an_invisible_boundary_is_not_a_pre_roll() -> None:
    frames = _plain(40, (40, 60, 80))
    frames[14:][(slice(None), *SUBJECT)] = torch.tensor([20, 200, 40], dtype=torch.uint8)
    frames[20:, 0:2, 0:2] = 150
    regions = [_region("a", 0, 20), _region("b", 20, 40)]
    assert cutouts.detect(frames, regions, CFG) == []


def test_white_silhouette_fade_is_fitted() -> None:
    frames = torch.cat([_plain(10, (40, 60, 80)), _plain(30, (150, 90, 30))])
    frames[:15][(slice(None), *SUBJECT)] = torch.tensor([60, 30, 30], dtype=torch.uint8)
    frames[15:18][(slice(None), *SUBJECT)] = 250  # white, held for 3 frames
    for i, a in enumerate((0.75, 0.5, 0.25, 0.0)):  # then a linear fade to the plate
        plate = torch.tensor([150, 90, 30], dtype=torch.float32)
        frames[18 + i][SUBJECT] = (a * 250 + (1 - a) * plate).round().to(torch.uint8)
    found = cutouts.detect(frames, [_region("a", 0, 10), _region("b", 10, 40)], CFG)
    assert len(found) == 1
    assert (found[0].start, found[0].end, found[0].flash) == (10, 15, Fade(hold_end=17, zero=21))


def test_full_cuts_and_motion_are_not_cut_outs() -> None:
    frames = torch.cat([_plain(10, (40, 60, 80)), _plain(10, (150, 90, 30))])
    for f in range(20):  # a small object moving every frame: never a spike
        frames[f, 2:6, f : f + 4] = 255
    assert cutouts.detect(frames, [_region("a", 0, 10), _region("b", 10, 20)], CFG) == []


def test_events_ignore_an_animating_band() -> None:
    frames = _plain(10, (40, 60, 80))
    frames[5:][(slice(None), *SUBJECT)] = 200
    closed = Region("a", 0, 10, 0, W, 0, frozenset({4, 5}))
    assert cutouts.events(cutouts.change_maps(frames), [closed], CFG) == {}
    assert list(cutouts.events(cutouts.change_maps(frames), [_region("a", 0, 10)], CFG)) == [5]


def test_independent_rows_and_tiles_are_not_cut_outs() -> None:
    frames = _plain(24, (0, 0, 0))
    frames[:, :8] = 60
    frames[7:, 8:16] = 120  # middle row appears a frame after the declared boundary
    frames[10:, 16:24, :16] = 180
    frames[10:, 16:24, 16:] = 100
    frames[14:, :12, :16] = 230  # unmodelled full tile change
    frames[20:] = 150
    regions = [
        Region("top", 0, 20, 0, W, 0, frozenset(), y1=1 / 3),
        Region("middle", 6, 20, 0, W, 0, frozenset(), y0=1 / 3, y1=2 / 3),
        Region("left", 10, 14, 0, W // 2, 0, frozenset(), y0=2 / 3),
        Region("right", 10, 14, W // 2, W, 0, frozenset(), y0=2 / 3),
        Region("grid", 13, 20, 0, W, 0, frozenset(), grid=(2, 2)),
        _region("full", 20, 24),
    ]
    changes = cutouts.change_maps(frames)
    assert cutouts.events(changes, regions, CFG) == {}
    assert cutouts.detect(frames, regions, CFG) == []


def test_subject_can_hold_over_a_change_inside_an_independent_panel() -> None:
    frames = _plain(24, (40, 60, 80))
    frames[10:, 12:] = 120
    frames[:16, 13:21, 12:20] = 200
    regions = [
        Region("top", 0, 24, 0, W, 0, frozenset(), y1=0.5),
        Region("bottom_a", 0, 10, 0, W, 0, frozenset(), y0=0.5),
        Region("bottom_b", 10, 24, 0, W, 0, frozenset(), y0=0.5),
    ]
    found = cutouts.detect(frames, regions, CFG)
    assert [(c.start, c.end, c.continues) for c in found] == [(10, 16, "bottom_a")]


def test_scattered_frame_change_is_not_an_unlinked_subject() -> None:
    frames = _plain(24, (40, 60, 80))
    # Spread a substantial change across the frame without a coherent foreground.
    frames[12:20, 1:5, 1:5] = 200
    frames[12:20, 19:23, 27:31] = 200
    frames[12:20, 1:5, 27:31] = 200
    frames[12:20, 19:23, 1:5] = 200
    frames[20:] = 150
    regions = [_region("a", 0, 20), _region("b", 20, 24)]
    assert list(cutouts.events(cutouts.change_maps(frames), regions, CFG)) == [12]
    assert cutouts.detect(frames, regions, CFG) == []


def test_subject_only_from_what_pixels_show() -> None:
    ground = torch.zeros(H, W, dtype=torch.bool)
    ground[16:] = True
    assert cutouts.subject_of(ground, CFG) == "foreground"
    assert cutouts.subject_of(_area(), CFG) == "object"


def test_regions_follow_the_mask() -> None:
    template = json.loads((REPO / "templates/himachal_v1.json").read_text("utf-8"))
    regions = cutouts.regions_of(template, 180, 1280)
    assert all(r.slot_id not in {"shot_77", "shot_78"} for r in regions)  # cut-outs excluded
    strip = next(r for r in regions if r.slot_id == "shot_02")
    assert 20 not in strip.closed and 90 in strip.closed  # open while shown, closing later


class FakeSegmenter:
    def __init__(self) -> None:
        self.seen: list[int] = []

    def track(
        self, frames: list[torch.Tensor], prompt_index: int, prompt: torch.Tensor
    ) -> list[torch.Tensor]:
        self.seen = [int(f[0, 0, 0]) for f in frames]
        return [prompt.clone() for _ in frames]


def test_segment_skips_frames_where_nothing_moved() -> None:
    frames = _plain(8, (10, 10, 10))
    for f in range(8):
        frames[f, 0, 0, 0] = f  # frame id, outside the subject's surroundings
    frames[5:][(slice(None), *SUBJECT)] = 200  # the subject changes once, at 5
    fake = FakeSegmenter()
    masks, ran = cutout_mattes.segment(frames, _area(), 2, fake, CFG)
    assert fake.seen == [0, 2, 5] and ran == 3 and len(masks) == 8
    assert all(bool(m[SUBJECT].all()) for m in masks)


def test_layers_validate_in_a_template() -> None:
    template = json.loads((REPO / "templates/himachal_v1.json").read_text("utf-8"))
    template["layers"] = [la for la in template["layers"] if "cutout" not in la]
    regions = cutouts.regions_of(template, 180, 1280)
    seed = torch.zeros(4, 4, dtype=torch.bool)
    found = [
        Cutout(5, 37, seed, 36, "shot_01", "object", Fade(hold_end=39, zero=43)),
        Cutout(475, 490, seed, 475, None, "foreground", None),
    ]
    rect = {"x": 0.0, "y": 0.2891, "w": 1.0, "h": 0.4219}
    layers = cutouts.cutout_layers(found, regions, rect, 30, 90)
    assert [(la["id"], la["zIndex"]) for la in layers] == [
        ("cutout_090", 2), ("cutout_091", 2), ("cutout_092", 1)
    ]  # fmt: skip
    flash = layers[1]
    assert flash["presets"] == [{"name": "silhouette_white", "fromMs": 0, "toMs": 200}]
    assert [(k["tMs"], k["opacity"]) for k in flash["geometry"]["keyframes"]] == [
        (0, 1), (67, 1), (200, 0)
    ]  # fmt: skip
    assert "continues" not in layers[2]["cutout"]
    doc = copy.deepcopy(template)
    doc["layers"] += layers
    expand_presets(doc)  # as run.main does after adding cut-outs (ADR 0003)
    validate_project(doc)


@pytest.mark.skipif(
    not (Path(CFG["model_dir"]) / "model.safetensors").is_file(),
    reason="SAM 2.1 weights not installed (make models)",
)
def test_sam2_tracks_a_plain_square() -> None:
    frames = _plain(3, (30, 30, 30))
    frames[(slice(None), *SUBJECT)] = torch.tensor([230, 200, 40], dtype=torch.uint8)
    masks = cutout_mattes.Sam2Video(Path(CFG["model_dir"])).track(list(frames), 1, _area())
    for m in masks:
        inter = int((m & _area()).sum())
        assert inter / int((m | _area()).sum()) > 0.7


def test_detection_that_reads_the_layout_as_cut_outs_is_dropped() -> None:
    """v4's collage fired 84 times in 12 s (38x the video in SAM work, >1 h of GPU) while real
    Reels stay near 1/s and under 1x; past the caps no cut-out is kept."""
    cfg = cutouts.load_config()
    seed = torch.zeros(4, 4, dtype=torch.bool)
    template = {"meta": {"fps": 25, "durationMs": 12_200}}

    def cut(start: int, end: int) -> Cutout:
        return Cutout(start, end, seed, start, None, "person", None)

    real = [cut(i * 20, i * 20 + 15) for i in range(14)]  # like v1: 14 short cut-outs
    assert not cutouts.unreliable(real, template, cfg)
    misfire = [cut(0, 140) for _ in range(84)]  # like v4: 84 long overlapping spans
    assert cutouts.unreliable(misfire, template, cfg)
    assert not cutouts.unreliable([], template, cfg)


def test_a_subject_edge_moving_a_pixel_still_counts_as_held() -> None:
    # Himachal's hero behind the strip popping at 16: the boundary covers a narrow part of the
    # subject, whose one-pixel rim changed with the camera; its inside stayed
    area = torch.zeros(20, 20, dtype=torch.bool)
    area[2:18, 4:10] = True
    footprint = torch.zeros(20, 20, dtype=torch.bool)
    footprint[:, 7:] = True
    stayed = torch.ones(1, 20, 20, dtype=torch.bool)
    stayed[0, :, 10:] = False  # the new footage behind the subject
    stayed[0, 2:18, 9] = False  # the subject's rim
    assert cutouts._held_at(area, 5, [(0, footprint)], stayed, CFG) == [0]
    stayed[0, 2:18, 7:9] = False  # the subject itself changed
    assert cutouts._held_at(area, 5, [(0, footprint)], stayed, CFG) == []
