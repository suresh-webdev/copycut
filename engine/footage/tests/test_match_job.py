"""Matching what the phone sends (ADR 0005): a bundle of profiles, checked as untrusted."""

from __future__ import annotations

import json
import subprocess
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from copycut_footage.describe import Box, Description
from copycut_footage.features import FrameFeat
from copycut_footage.match_job import clips_from, unpack
from copycut_footage.profile import VERSION, Profile, save
from copycut_schema import check_project

REPO = Path(__file__).resolve().parents[3]
KEY = "b" * 64


def _bundle(tmp: Path, manifest: dict[str, object], extra: dict[str, bytes] | None = None) -> Path:
    store = tmp / "store"
    frames = [FrameFeat(t, 120.0, 50.0, 0.0, 2.0, 0.5, 0.0) for t in range(0, 30_000, 200)]
    desc = [
        Description(t, "", [Box("person", 0.4, 0.2, 0.6, 0.95)]) for t in range(0, 30_000, 2000)
    ]
    save(store, KEY, Profile(frames, [frames[0]], None, desc), {"version": VERSION})
    out = tmp / "bundle.zip"
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("manifest.json", json.dumps(manifest))
        for f in (store / KEY).iterdir():
            z.write(f, f"{KEY}/{f.name}")
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return out


GOOD = {"clips": [{"key": KEY, "durationMs": 30_000, "width": 1080, "height": 1920, "fps": 30}]}


def test_a_bundle_of_profiles_fills_the_template(tmp_path: Path) -> None:
    bundle = _bundle(tmp_path, GOOD)
    out = tmp_path / "project.json"
    done = subprocess.run(
        [sys.executable, "-m", "copycut_footage.match_job", "--template",
         str(REPO / "templates/himachal_v1.json"), "--bundle", str(bundle), "--out", str(out)],
        capture_output=True, text=True, timeout=300,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    project = json.loads(out.read_text())
    assert check_project(project) == []
    assert project["assets"][0]["id"] == "clip_01" and project["assets"][0]["uri"] == KEY
    # this profile carries no picture vectors: the fit says the look check did not run
    assert json.loads((tmp_path / "fit.json").read_text())["lookChecked"] is False
    assert "look check OFF" in done.stdout


@pytest.mark.parametrize(
    ("manifest", "extra", "why"),
    [
        (GOOD, {"../evil.txt": b"x"}, "unexpected file"),
        (GOOD, {f"{KEY}/../../x": b"x"}, "unexpected file"),
        ({"clips": [{**GOOD["clips"][0], "key": "c" * 64}]}, None, "missing"),  # type: ignore[index]
        ({"clips": [{**GOOD["clips"][0], "key": "../etc"}]}, None, "bad clip key"),  # type: ignore[index]
        ({"clips": []}, None, "1-200 clips"),
    ],
)
def test_bad_bundles_are_refused(
    tmp_path: Path, manifest: dict[str, object], extra: dict[str, bytes] | None, why: str
) -> None:
    bundle = _bundle(tmp_path, manifest, extra)
    work = tmp_path / "work"
    with pytest.raises(ValueError, match=why):
        clips_from(unpack(bundle, work), work)
    assert not (tmp_path / "evil.txt").exists()


def test_the_look_check_needs_vectors_of_one_size_on_the_template_and_every_clip() -> None:
    import torch

    from copycut_footage.match_job import look_checkable

    def clip(size: int | None) -> tuple[Any, Any]:
        vectors = None if size is None else [(0, torch.zeros(size))]
        return SimpleNamespace(), SimpleNamespace(embeddings=vectors)

    refs = {"shot_01_start": torch.zeros(768)}
    assert look_checkable([clip(768), clip(768)], refs)
    assert not look_checkable([clip(768), clip(None)], refs)  # one clip analysed without the model
    assert not look_checkable([clip(768), clip(512)], refs)  # vectors from another model
    assert not look_checkable([clip(768)], None)  # the template's vectors were not shipped
    assert not look_checkable([clip(768)], {})


def test_every_catalog_template_ships_reference_vectors_for_its_shots() -> None:
    """Without them the look check is off for every user (`look_checkable`)."""
    from copycut_footage.content import read_npz

    templates = sorted((REPO / "templates").glob("*.json"))
    assert templates
    for path in templates:
        vectors = read_npz(path.with_suffix(".npz"))
        shots = [
            la["slot"]["slotId"]
            for la in json.loads(path.read_text())["layers"]
            if la["type"] == "video_region" and "cutout" not in la
        ]
        bare = [s for s in shots if not any(f"{s}_{p}" in vectors for p in ("start", "mid", "end"))]
        assert not bare, f"{path.stem}: no reference vectors for {bare}"
        assert {v.numel() for v in vectors.values()} == {768}
