"""Footage profiles (ADR 0004): analysed once, reused, recomputed when settings change, and
deleted after the retention window (root CLAUDE.md §10)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
import torch

from copycut_footage.config import MatchConfig
from copycut_footage.describe import Box, Description
from copycut_footage.features import FrameFeat, decode
from copycut_footage.match import Models, build_profile
from copycut_footage.profile import VERSION, Profile, digest, get_or_build, load, prune, save

PARAMS = {"version": 4, "fps": 5, "proxy_width": 320, "embed": [1.0, 398, 224, 1.6, 4]}


def _profile(embs: bool = True) -> Profile:
    frames = [FrameFeat(t, 100.5, 40.0, 3.0, 2.5, 1.25, 0.0) for t in (0, 200, 400)]
    scenes = [FrameFeat(t, 0, 0, 0, 0, 0, 30.0 if t == 33 else 0.5) for t in (0, 33, 67)]
    vecs = torch.nn.functional.normalize(torch.randn(2, 8), dim=1)
    descs = [Description(0, "a man walking on a beach", [Box("person", 0.4, 0.3, 0.6, 0.9)]),
             Description(2000, "the sea", [])]  # fmt: skip
    colour = [(0, [1.0, 2.5, 0.0] + [0.0] * 5), (1000, [3.0] * 8)]
    embeddings = [(0, vecs[0]), (1000, vecs[1])] if embs else None
    return Profile(frames, scenes, embeddings, descs, colour)


def test_profile_round_trips_exactly(tmp_path: Path) -> None:
    made = _profile()
    save(tmp_path, "abc", made, PARAMS)
    got = load(tmp_path, "abc", PARAMS)
    assert got is not None
    assert got.frames == made.frames and got.scenes == made.scenes
    assert got.descriptions == made.descriptions and got.colour == made.colour
    assert got.embeddings is not None and made.embeddings is not None
    for (t1, v1), (t2, v2) in zip(got.embeddings, made.embeddings, strict=True):
        assert t1 == t2 and torch.allclose(v1, v2)
    save(tmp_path, "noemb", _profile(embs=False), {**PARAMS, "embed": None})
    assert load(tmp_path, "noemb", {**PARAMS, "embed": None}) == _profile(embs=False)


def test_other_settings_or_damage_mean_recompute(tmp_path: Path) -> None:
    save(tmp_path, "abc", _profile(), PARAMS)
    assert load(tmp_path, "abc", {**PARAMS, "fps": 10}) is None  # other analysis settings
    assert load(tmp_path, "missing", PARAMS) is None
    (tmp_path / "abc" / "embeddings.f32").write_bytes(b"\x00" * 12)  # truncated
    assert load(tmp_path, "abc", PARAMS) is None


def test_built_once_then_reused(tmp_path: Path) -> None:
    calls = []

    def build() -> Profile:
        calls.append(1)
        return _profile()

    first, reused_first = get_or_build(tmp_path, "k", PARAMS, build)
    second, reused_second = get_or_build(tmp_path, "k", PARAMS, build)
    assert calls == [1] and (reused_first, reused_second) == (False, True)
    assert second.frames == first.frames


def test_key_is_the_content_not_the_name(tmp_path: Path) -> None:
    a, b, c = tmp_path / "a.mp4", tmp_path / "renamed.mp4", tmp_path / "c.mp4"
    a.write_bytes(b"same bytes")
    b.write_bytes(b"same bytes")
    c.write_bytes(b"other bytes")
    assert digest(a) == digest(b) != digest(c)


def test_prune_deletes_profiles_past_retention(tmp_path: Path) -> None:
    for key in ("old", "fresh"):
        save(tmp_path, key, _profile(), PARAMS)
    now = time.time()
    eight_days = now - 8 * 86400
    os.utime(tmp_path / "old", (eight_days, eight_days))
    assert prune(tmp_path, 7, now) == 1
    assert not (tmp_path / "old").exists() and (tmp_path / "fresh").is_dir()
    # using a profile restarts its window
    os.utime(tmp_path / "fresh", (eight_days, eight_days))
    assert load(tmp_path, "fresh", PARAMS) is not None
    assert prune(tmp_path, 7, now) == 0
    assert prune(tmp_path / "nothing-here", 7, now) == 0


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_one_decode_gives_features_embedding_and_description_frames(tmp_path: Path) -> None:
    clip = tmp_path / "c.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:d=4:r=30",
         "-pix_fmt", "yuv420p", str(clip)],
        check=True, timeout=60,
    )  # fmt: skip
    got = decode(clip, 5, 160, (1.0, 64, 36), "", [(0.5, 128, 72), (1.0, 32, 18)])
    assert len(got.frames) == 20 and len(got.scenes) == 120
    assert len(got.rgb) == 4 * 64 * 36 * 3  # 1 fps over 4 s
    assert len(got.files[0]) == 2 * 128 * 72 * 3  # 0.5 fps over 4 s
    assert len(got.files[1]) == 4 * 32 * 18 * 3
    alone = decode(clip, 5, 160, None, "", [(0.5, 128, 72)])
    assert alone.rgb == b"" and alone.files == got.files[:1]


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_the_server_job_command_writes_one_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`python -m copycut_footage.analyse` (ADR 0005: what the server runs for one proxy)."""
    clip = tmp_path / "c.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:d=2:r=30",
         "-pix_fmt", "yuv420p", str(clip)],
        check=True, timeout=60,
    )  # fmt: skip
    env = {**os.environ, "COPYCUT_MODELS_DIR": str(tmp_path / "no-models")}
    out = tmp_path / "out"
    done = subprocess.run(
        [sys.executable, "-m", "copycut_footage.analyse", "--video", str(clip), "--out", str(out)],
        capture_output=True, text=True, check=True, timeout=300, env=env,
    )  # fmt: skip
    key = done.stdout.strip()
    assert key == digest(clip) and (out / key / "profile.json").is_file()
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"not a video")
    refused = subprocess.run(
        [sys.executable, "-m", "copycut_footage.analyse", "--video", str(bad), "--out", str(out)],
        capture_output=True, text=True, timeout=60, env=env,
    )  # fmt: skip
    assert refused.returncode != 0 and "rejected" in refused.stderr


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_a_clip_shorter_than_one_sample_is_still_described(tmp_path: Path) -> None:
    """A 0.78 s GoPro clip gave 0 frames at 0.5 fps and the whole decode failed."""
    clip = tmp_path / "short.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:d=0.8:r=30",
         "-pix_fmt", "yuv420p", str(clip)],
        check=True, timeout=60,
    )  # fmt: skip
    got = decode(clip, 5, 160, (1.0, 64, 36), "", [(0.5, 128, 72), (1.0, 32, 18)])
    assert len(got.files[0]) >= 128 * 72 * 3 and len(got.files[1]) >= 32 * 18 * 3


class _Looks:
    """Stands in for SigLIP: a picture's mean colour as its vector."""

    def images(self, crops: list[torch.Tensor]) -> torch.Tensor:
        return torch.nn.functional.normalize(
            torch.stack([c.float().mean((0, 1)) for c in crops]), dim=1
        )


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_a_version_5_profile_keeps_all_but_its_looks(tmp_path: Path) -> None:
    """Version 6 only changed the colours of the frames the looks are made from: the stored
    measures stay and the looks are made again."""
    clip = tmp_path / "clip.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=160x90:rate=10:duration=2",
         "-pix_fmt", "yuv420p", str(clip)], check=True, timeout=60,
    )  # fmt: skip
    cfg = MatchConfig.load()
    models = Models(cfg)
    models.siglip_ok, models.florence_ok = True, False
    models._siglip = _Looks()  # type: ignore[assignment]
    store = tmp_path / "profiles"
    first, _ = build_profile(clip, 160, 90, cfg, store, models)
    assert first.embeddings is not None and len(first.embeddings) == 2  # 1 fps over 2 s

    folder = store / digest(clip)
    doc = json.loads((folder / "profile.json").read_text())
    doc["params"]["version"] = VERSION - 1
    doc["colour"]["times"][0] = 7  # a mark: stored values are kept, not measured again
    (folder / "profile.json").write_text(json.dumps(doc))
    (folder / "embeddings.f32").write_bytes(bytes(len((folder / "embeddings.f32").read_bytes())))

    again, reused = build_profile(clip, 160, 90, cfg, store, models)
    assert not reused
    assert again.colour is not None and again.colour[0][0] == 7
    assert again.frames == first.frames
    assert again.embeddings is not None
    for (t, old), (u, new) in zip(first.embeddings, again.embeddings, strict=True):
        assert t == u and torch.allclose(old, new)
    assert json.loads((folder / "profile.json").read_text())["params"]["version"] == VERSION
