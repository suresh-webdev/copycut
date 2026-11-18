"""Footage profiles (ADR 0004): analysed once, reused, recomputed when settings change, and
deleted after the retention window (root CLAUDE.md §10)."""

from __future__ import annotations

import os
import time
from pathlib import Path

import torch

from copycut_footage.features import FrameFeat
from copycut_footage.profile import Profile, digest, get_or_build, load, prune, save

PARAMS = {"version": 1, "fps": 5, "proxy_width": 320, "embed": [1.0, 398, 224, 1.6, 4]}


def _profile(embs: bool = True) -> Profile:
    frames = [FrameFeat(t, 100.5, 40.0, 3.0, 2.5, 1.25, 0.0) for t in (0, 200, 400)]
    scenes = [FrameFeat(t, 0, 0, 0, 0, 0, 30.0 if t == 33 else 0.5) for t in (0, 33, 67)]
    vecs = torch.nn.functional.normalize(torch.randn(2, 8), dim=1)
    return Profile(frames, scenes, [(0, vecs[0]), (1000, vecs[1])] if embs else None)


def test_profile_round_trips_exactly(tmp_path: Path) -> None:
    made = _profile()
    save(tmp_path, "abc", made, PARAMS)
    got = load(tmp_path, "abc", PARAMS)
    assert got is not None
    assert got.frames == made.frames and got.scenes == made.scenes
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
