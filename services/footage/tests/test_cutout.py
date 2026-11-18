"""Cut-outs from the user's footage (ADR 0004 item 5): planned from the slot's clip and the
stored descriptions; the alpha video carries the clip's own pixels with the matte."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import torch

from copycut_footage.config import MatchConfig
from copycut_footage.cutout import plan, read_frames, sam_size, write_alpha
from copycut_footage.describe import Box, Description

REPO = Path(__file__).resolve().parents[3]
LAB = MatchConfig.load().labels
PERSON = Box("person", 0.3, 0.2, 0.7, 0.95)


@pytest.fixture
def project() -> dict[str, Any]:
    doc: dict[str, Any] = json.loads((REPO / "templates/himachal_v1.json").read_text())
    doc["kind"] = "project"
    doc["assets"] = [{"id": "clip_01", "kind": "video", "durationMs": 60_000, "width": 1080,
                      "height": 1920, "uri": "clip_01.mp4"}]  # fmt: skip
    hero = next(la for la in doc["layers"] if la["id"] == "hero")
    hero["slot"]["source"] = {"assetId": "clip_01", "inMs": 10_000,
                              "outMs": 10_000 + hero["endMs"] - hero["startMs"]}  # fmt: skip
    return doc


def test_a_cut_out_is_the_same_moment_of_its_slots_clip(project: dict[str, Any]) -> None:
    hero = next(la for la in project["layers"] if la["id"] == "hero")
    cut = next(la for la in project["layers"] if la["id"] == "hero_cut")
    descs = {"clip_01": [Description(t, "", [PERSON]) for t in range(10_000, 12_000, 500)]}
    jobs, unmade = plan(project, descs, LAB)
    job = next(j for j in jobs if j.layer_id == "hero_cut")
    offset = 10_000 - hero["startMs"]
    assert (job.in_ms, job.out_ms) == (cut["startMs"] + offset, cut["endMs"] + offset)
    assert job.asset_id == "clip_01" and job.box == PERSON
    assert job.in_ms <= job.prompt_ms < job.out_ms
    assert "fg_cut" in unmade  # its slot was left empty


def test_no_subject_of_the_kind_means_no_cut_out(project: dict[str, Any]) -> None:
    tiny = Box("person", 0.5, 0.5, 0.52, 0.55)  # too small to cut out
    boat = Box("boat", 0.1, 0.1, 0.9, 0.9)
    descs = {"clip_01": [Description(t, "", [tiny, boat]) for t in range(10_000, 12_000, 500)]}
    jobs, unmade = plan(project, descs, LAB)
    assert not jobs and {"hero_cut", "hero_flash"} <= set(unmade)


def test_sam_size_keeps_the_aspect() -> None:
    assert sam_size(1080, 1920, 1024) == (576, 1024)
    assert sam_size(3840, 2160, 1024) == (1024, 576)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_alpha_video_keeps_the_clips_pixels_inside_the_matte(tmp_path: Path) -> None:
    clip = tmp_path / "c.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=0x30a050:s=320x180:d=2:r=30",
         "-pix_fmt", "yuv420p", str(clip)],
        check=True, timeout=60,
    )  # fmt: skip
    frames = read_frames(clip, 500, 1000, 30.0, 160, 90)
    assert len(frames) == 15 and frames[0].shape == (90, 160, 3)
    mask = torch.zeros(90, 160, dtype=torch.bool)
    mask[:, 80:] = True  # right half is the "subject"
    out = tmp_path / "a.webm"
    write_alpha(clip, 500, 1000, [mask] * len(frames), 30.0, out)
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-c:v", "libvpx-vp9", "-i", str(out), "-frames:v", "1",
         "-f", "rawvideo", "-pix_fmt", "rgba", "-"],
        capture_output=True, check=True, timeout=60,
    ).stdout  # fmt: skip
    px = torch.frombuffer(bytearray(raw), dtype=torch.uint8).view(180, 320, 4)
    assert px[90, 40, 3] < 20 and px[90, 280, 3] > 235  # transparent left, opaque right
    assert abs(int(px[90, 280, 1]) - 0xA0) < 12  # the clip's own green, full resolution
