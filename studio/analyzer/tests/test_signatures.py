"""Slot signatures without the model weights: a fake embedder stands in for SigLIP 2."""

from __future__ import annotations

import shutil
import struct
import subprocess
import zipfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any, ClassVar

import pytest
import torch
import torch.nn.functional as F

from copycut_analyzer import clip_sampling, motion
from copycut_analyzer import signatures as sig
from copycut_analyzer.config import AnalyzerConfig
from copycut_analyzer.run import analyze
from copycut_schema import check_project

CFG = AnalyzerConfig.load()
MOTION = CFG.signatures["motion"]


def _texture(h: int, w: int, seed: int = 0) -> torch.Tensor:
    """Smooth random greyscale texture (0-255) with detail at several scales."""
    g = torch.Generator().manual_seed(seed)
    out = torch.zeros(h, w)
    for cells in (8, 24):
        noise = torch.rand(1, 1, cells, cells * w // h + 1, generator=g)
        out += F.interpolate(noise, size=(h, w), mode="bicubic", align_corners=False)[0, 0]
    return (out - out.min()) / (out.max() - out.min()) * 255


def _pan(steps: int, dx: int, dy: int) -> torch.Tensor:
    """A 96x160 window sliding over a big texture by (dx, dy) per frame: the camera moves by
    (dx, dy), so the content moves by (-dx, -dy)."""
    big = _texture(400, 400)
    return torch.stack([big[100 + i * dy : 196 + i * dy, 100 + i * dx : 260 + i * dx]
                        for i in range(steps)])  # fmt: skip


def test_phase_shift_recovers_content_motion() -> None:
    clip = _pan(3, 4, -2)
    for dx, dy in motion.phase_shifts(clip):
        assert dx == pytest.approx(-4, abs=0.3) and dy == pytest.approx(2, abs=0.3)


def test_camera_pan_tilt_and_static() -> None:
    right = motion.camera_motion(_pan(10, 3, 0), 30, 360, MOTION)
    assert right is not None and right["type"] == "pan" and right["dir"] == "right"
    assert right["speed"] == "medium"  # 3 px/frame on a 360 px frame = 0.25 widths/s
    up = motion.camera_motion(_pan(10, 0, -2), 30, 360, MOTION)
    assert up is not None and up["type"] == "tilt" and up["dir"] == "up"
    still = motion.camera_motion(_pan(10, 0, 0), 30, 360, MOTION)
    assert still == {"type": "static", "speed": "slow"}


def test_camera_shake_is_handheld() -> None:
    big = _texture(400, 400)
    offsets = [(0, 0), (3, -2), (-1, 2), (2, 1), (-3, -1), (1, 3), (-2, -2), (3, 0)]
    clip = torch.stack([big[100 + y : 196 + y, 100 + x : 260 + x] for x, y in offsets])
    shake = motion.camera_motion(clip, 30, 360, MOTION)
    assert shake is not None and shake["type"] == "handheld"


def test_camera_zoom_in() -> None:
    big = _texture(400, 400)[None, None]
    frames = []
    for i in range(8):
        h, w = round(192 * 0.97**i), round(320 * 0.97**i)  # a shrinking window: zooming in
        y0, x0 = 200 - h // 2, 200 - w // 2
        frames.append(F.interpolate(big[:, :, y0 : y0 + h, x0 : x0 + w], size=(96, 160),
                                    mode="bilinear", align_corners=False)[0, 0])  # fmt: skip
    zoom = motion.camera_motion(torch.stack(frames), 30, 360, MOTION)
    assert zoom is not None and zoom["type"] == "zoom" and zoom["dir"] == "in"


def test_too_little_footage_is_not_measured() -> None:
    assert motion.camera_motion(torch.zeros(5, 10, 200), 30, 360, MOTION) is None
    assert motion.camera_motion(torch.zeros(1, 96, 160), 30, 360, MOTION) is None


def _layer(mask: bool) -> dict[str, Any]:
    layer: dict[str, Any] = {
        "id": "clip_001", "type": "video_region", "startMs": 1000, "endMs": 2000,
        "geometry": {"keyframes": [{"tMs": 0, "x": 0.0, "y": 0.25, "w": 0.5, "h": 0.5,
                                    "ease": "hold"}]},
        "slot": {"slotId": "shot_001", "signature": {}},
    }  # fmt: skip
    if mask:  # the window closes from the full region to its top half over the clip
        layer["mask"] = {"keyframes": [
            {"tMs": 0, "x": 0.0, "y": 0.25, "w": 0.5, "h": 0.5, "ease": "linear"},
            {"tMs": 1000, "x": 0.0, "y": 0.25, "w": 0.5, "h": 0.25, "ease": "linear"},
        ]}  # fmt: skip
    return layer


def test_visible_rect_is_geometry_clipped_by_the_mask() -> None:
    assert sig.visible_rect(_layer(False), 30, 30, 200, 400) == (0, 100, 100, 300)
    assert sig.visible_rect(_layer(True), 30, 30, 200, 400) == (0, 100, 100, 300)
    assert sig.visible_rect(_layer(True), 45, 30, 200, 400) == (0, 100, 100, 250)


def test_sample_frames_keep_away_from_cuts() -> None:
    assert sig.sample_frames(0, 30, 2) == (2, 15, 27)
    assert sig.sample_frames(10, 14, 2) == (11, 12, 12)  # 4 frames: margin 1
    assert sig.sample_frames(5, 6, 2) == (5, 5, 5)


def test_a_thin_frame_borrows_the_most_visible_one() -> None:
    cfg = {**CFG.signatures, "min_crop_px": 60, "inset_px": 0}
    crops, observable = sig.plan_crops(_layer(True), (30, 60), 30, 200, 400, cfg)
    assert observable
    assert all(min(r[2] - r[0], r[3] - r[1]) >= 60 for _, r in crops)
    _, observable = sig.plan_crops(
        _layer(True), (30, 60), 30, 200, 400, {**cfg, "min_crop_px": 150}
    )
    assert not observable


def test_polygon_crops_exclude_neighbours_and_intersect_the_mask() -> None:
    base = _layer(False)
    box = {"tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1}
    base["geometry"]["keyframes"] = [box]
    triangle = {
        **base,
        "id": "triangle",
        "clip": {"shape": "polygon", "points": [[0, 0], [1, 0], [0, 1]]},
        "tracks": {"clipProgress": [{"tMs": 0, "v": 0.9999}]},
        "mask": {"keyframes": [{**box, "x": 0.125, "w": 0.875}]},
    }
    layers = [base, triangle]  # same zIndex, later footage is above
    _, lower = clip_sampling.span_for(base, layers, 0, 30, 192, 192)
    _, upper = clip_sampling.span_for(triangle, layers, 1, 30, 192, 192)
    assert lower is not None and upper is not None
    assert upper[35][0] >= 24 and upper[35][2] + upper[35][3] < 192
    # Either the diagonal or the rectangular mask can leave the underlying shot visible.
    x0, y0, x1, _ = lower[35]
    assert x0 + y0 > 192 or x1 <= 24


def test_crops_follow_tile_order_and_skip_fully_occluded_frames() -> None:
    base = _layer(False)
    base["geometry"]["keyframes"] = [{"tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1}]
    tiles = {
        **base,
        "id": "tiles",
        "clip": {"shape": "tiles", "cols": 2, "rows": 2, "order": [0, 3, 1, 2]},
        "tracks": {"clipProgress": [{"tMs": 0, "v": 0, "ease": "hold"}, {"tMs": 200, "v": 1}]},
    }
    layers = [base, tiles]
    span, lower = clip_sampling.span_for(base, layers, 0, 30, 192, 192)
    _, upper = clip_sampling.span_for(tiles, layers, 1, 30, 192, 192)
    assert lower is not None and upper is not None
    assert lower[30][0] >= 96 or lower[30][1] >= 96
    assert lower[36] == (0, 0, 0, 0)
    assert upper[30][2] <= 96 and upper[30][3] <= 96
    crops, observable = sig.plan_crops(base, span, 30, 192, 192, CFG.signatures, lower)
    assert observable and len(crops) == 3 and all(f < 36 for f, _ in crops)


def test_a_clip_that_opens_is_sampled_once_it_is_open() -> None:
    base = _layer(False)
    opening: dict[str, Any] = {
        **base,
        "clip": {"shape": "polygon", "points": [[0, 0], [1, 0], [1, 1], [0, 1]]},
        "tracks": {"clipProgress": [{"tMs": 0, "v": 0.5, "ease": "hold"}, {"tMs": 200, "v": 1}]},
    }
    assert clip_sampling.clear_run(opening, (30, 60), 30) == (36, 60)
    never = {**opening, "tracks": {"clipProgress": [{"tMs": 0, "v": 0.9999}]}}
    assert clip_sampling.clear_run(never, (30, 60), 30) == (30, 60)


def test_a_smeared_or_blurred_frame_is_not_sampled() -> None:
    whip = {"motionSmear": [{"tMs": 0, "v": 90}, {"tMs": 100, "v": 0}],
            "blur": [{"tMs": 0, "v": 0, "ease": "hold"}, {"tMs": 900, "v": 12}]}  # fmt: skip
    assert clip_sampling.clear_run({**_layer(False), "tracks": whip}, (30, 60), 30) == (33, 57)
    always = {"blur": [{"tMs": 0, "v": 3}], "brightness": [{"tMs": 0, "v": 0.5}]}
    assert clip_sampling.clear_run({**_layer(False), "tracks": always}, (30, 60), 30) == (30, 60)


def test_a_negative_or_hidden_frame_is_not_sampled() -> None:
    hold = [{"tMs": 0, "v": 1, "ease": "hold"}, {"tMs": 200, "v": 0, "ease": "hold"}]
    flicker = {"invert": hold, "opacity": [*hold, {"tMs": 400, "v": 1, "ease": "hold"}]}
    # frames 30-35 negative, 36-41 hidden, the picture from 42
    assert clip_sampling.clear_run({**_layer(False), "tracks": flicker}, (30, 60), 30) == (42, 60)


def test_an_over_exposed_entry_is_not_sampled() -> None:
    # frames 30-32 washed out, the picture from 33; also through a clip that never opens fully
    washed = {"brightness": [{"tMs": 0, "v": 8, "ease": "hold"}, {"tMs": 100, "v": 1}]}
    assert clip_sampling.clear_run({**_layer(False), "tracks": washed}, (30, 60), 30) == (33, 60)
    band = {**washed, "clipProgress": [{"tMs": 0, "v": 0.9999}]}
    shaped = {**_layer(False), "clip": {"shape": "polygon", "points": []}, "tracks": band}
    assert clip_sampling.clear_run(shaped, (30, 60), 30) == (33, 60)


def test_frames_under_a_layer_above_are_skipped() -> None:
    base = _layer(False)
    over = {**_layer(False), "id": "cut", "zIndex": 1, "startMs": 1500, "endMs": 1800}
    beside = {**over, "geometry": {"keyframes": [{"tMs": 0, "x": 0.6, "y": 0.25, "w": 0.4,
                                                  "h": 0.5, "ease": "hold"}]}}  # fmt: skip
    assert sig.free_span(base, [base, over], 30, 200, 400) == (30, 45)  # frames 45-53 covered
    assert sig.free_span(base, [base, beside], 30, 200, 400) == (30, 60)  # no overlap
    whole = {**over, "startMs": 1000, "endMs": 2000}
    assert sig.free_span(base, [base, whole], 30, 200, 400) == (30, 60)  # nothing free: all
    # the shot's own subject kept in front of a title covers nothing; in another look it does
    front = {**whole, "cutout": {"subject": "person", "continues": base["slot"]["slotId"]}}
    assert sig.free_span(base, [base, over, front], 30, 200, 400) == (30, 45)
    blink = [{"tMs": 0, "v": 0, "ease": "hold"}, {"tMs": 500, "v": 1, "ease": "hold"}]
    negative = {**front, "tracks": {"invert": [{"tMs": 0, "v": 1}], "opacity": blink}}
    assert sig.free_span(base, [base, negative], 30, 200, 400) == (30, 45)


def test_long_crops_become_near_square_tiles() -> None:
    strip = torch.zeros(540, 115, 3, dtype=torch.uint8)
    parts = sig.tiles(strip, 1.6, 4)
    assert len(parts) == 3 and sum(p.shape[0] for p in parts) == 540
    assert sig.tiles(torch.zeros(100, 120, 3, dtype=torch.uint8), 1.6, 4)[0].shape[1] == 120


def test_template_text_rows_are_cut_out() -> None:
    text = {"type": "text", "startMs": 0, "endMs": 1000, "position": {"x": 0.5, "y": 0.5},
            "style": {"sizeRel": 0.1}}  # fmt: skip
    rows = sig.text_rows([text], range(0, 1), 30, 400, 0)
    assert rows == [(180, 220)]
    assert sig.text_rows([text], range(30, 40), 30, 400, 0) == []  # not on screen then
    pin = {"rect": {"x": 0, "y": 0, "w": 1, "h": 1}, "keyframes": [
        {"tMs": 0, "corners": [[0.7, 0.5], [0.9, 0.5], [0.9, 0.8], [0.7, 0.7]]}]}  # fmt: skip
    assert sig.text_rows([{**text, "pin": pin}], range(0, 1), 30, 400, 2) == []  # pinned: kept
    crop = torch.arange(200).view(200, 1, 1).expand(200, 4, 3)  # rows 100..300 of the frame
    kept = sig.without_rows(crop, 0, 100, rows, 1.0, 1)
    assert kept.shape[0] == 160 and 100 not in kept[:, 0, 0].tolist()
    assert sig.without_rows(crop, 0, 100, rows, 1.0, 190) is crop  # too little left: unchanged


class FakeEmbedder:
    """Image embedding = normalised mean RGB; prompts name a colour ("red ...")."""

    scale = 10.0
    COLOURS: ClassVar[dict[str, tuple[float, float, float]]] = {
        "red": (1.0, 0.0, 0.0),
        "blue": (0.0, 0.0, 1.0),
        "green": (0.0, 1.0, 0.0),
    }

    def images(self, crops: Sequence[torch.Tensor]) -> torch.Tensor:
        vecs = torch.stack([c.reshape(-1, 3).float().mean(0) + 1e-3 for c in crops])
        return vecs / vecs.norm(dim=1, keepdim=True)

    def texts(self, prompts: Sequence[str]) -> torch.Tensor:
        vecs = torch.tensor([self.COLOURS.get(p.split()[0], (0.3, 0.3, 0.3)) for p in prompts])
        return vecs / vecs.norm(dim=1, keepdim=True)


def test_zero_shot_and_class_embeddings() -> None:
    fake = FakeEmbedder()
    classes = sig.class_embeddings(fake, {"a": ["red one", "red two"], "b": ["blue"]})
    label, p = sig.zero_shot(torch.tensor([0.9, 0.0, 0.1]), classes, ["a", "b"], 10.0)
    assert label == "a" and 0.5 < p <= 1


def test_npz_is_readable_by_numpy(tmp_path: Path) -> None:
    path = tmp_path / "e.npz"
    sig.save_npz(path, {"shot_001_mid": [0.5, -1.0, 2.0]})
    with zipfile.ZipFile(path) as z:
        data = z.read("shot_001_mid.npy")
    assert data[:6] == b"\x93NUMPY" and (10 + struct.unpack("<H", data[8:10])[0]) % 64 == 0
    np = pytest.importorskip("numpy")
    assert np.load(path)["shot_001_mid"].tolist() == [0.5, -1.0, 2.0]


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_describe_fills_every_slot(tmp_path: Path) -> None:
    reel = tmp_path / "reel.mp4"
    graph = (
        "color=c=0xCC2222:s=320x180:d=1:r=30[a];color=c=0x2222CC:s=320x180:d=1:r=30[b];"
        "color=c=0x22CC22:s=320x180:d=1:r=30[c];[a][b][c]concat=n=3[band];"
        "color=c=black:s=320x568:d=3:r=30[bg];[bg][band]overlay=0:194:shortest=1[out]"
    )
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anullsrc", "-filter_complex", graph,
         "-map", "[out]", "-an", "-pix_fmt", "yuv420p", str(reel)],
        check=True, timeout=120,
    )  # fmt: skip
    template = analyze(reel, "generated", CFG)
    prompts = {
        "shotType": {"wide": ["red wide"], "close": ["blue close"], "medium": ["green medium"]},
        "subject": {"scenery": ["red scenery"], "person": ["blue person"],
                    "animal": ["green animal"]},
    }  # fmt: skip
    cfg = {**CFG.signatures, "prompts": prompts}
    vectors = sig.describe(reel, template, cfg, CFG.mood, FakeEmbedder())
    assert check_project(template) == []
    clips = [la for la in template["layers"] if la["type"] == "video_region"]
    assert [la["slot"]["signature"]["shotType"] for la in clips] == ["wide", "close", "medium"]
    assert [la["slot"]["signature"]["subject"] for la in clips] == ["scenery", "person", "animal"]
    first = clips[0]["slot"]["signature"]
    assert first["refFrames"] == [f"emb:ref/{clips[0]['slot']['slotId']}_{p}"
                                  for p in ("start", "mid", "end")]  # fmt: skip
    assert first["motion"] == {"type": "static", "speed": "slow"}
    assert first["colorMood"] == "warm"
    assert len(vectors) == 9 and all(len(v) == 3 for v in vectors.values())
    assert set(template["provenance"]["confidence"]) >= {"shotType", "subject"}


def test_a_hidden_linked_shot_takes_its_first_shots_vectors() -> None:
    from copycut_analyzer.embed_template import with_linked

    def shot(slot_id: str, first: str | None = None) -> dict[str, Any]:
        slot = {"slotId": slot_id, **({"sameClipAs": first} if first else {})}
        return {"id": slot_id, "type": "video_region", "slot": slot}

    template = {"layers": [shot("opener"), shot("hidden", "opener"), shot("seen", "opener")]}
    vectors = {"opener_start": [1.0], "opener_end": [2.0], "seen_mid": [3.0]}
    out = with_linked(template, vectors)
    assert out["hidden_start"] == [1.0] and out["hidden_end"] == [2.0]
    assert "hidden_mid" not in out  # the first shot has none there
    assert {k: v for k, v in out.items() if k.startswith("seen")} == {"seen_mid": [3.0]}
