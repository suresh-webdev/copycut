from __future__ import annotations

import copy
import json
import struct
import zipfile
from pathlib import Path
from typing import Any

import pytest

from copycut_eval.signature_compare import (
    embedding_sanity,
    read_npz,
    score_signatures,
    signature_failures,
)
from copycut_eval.template_compare import load_thresholds

REPO = Path(__file__).resolve().parents[3]


@pytest.fixture
def key() -> dict[str, Any]:
    data: dict[str, Any] = json.loads((REPO / "templates/himachal_v1.json").read_text())
    return data


def _one_hot_vectors(slot_ids: list[str], dim: int) -> dict[str, list[float]]:
    """Each slot points along its own axis; start/mid/end differ slightly."""
    out = {}
    for i, s in enumerate(slot_ids):
        for j, pos in enumerate(("start", "mid", "end")):
            v = [0.0] * dim
            v[i] = 1.0
            v[(i + 1) % dim] = 0.1 * j
            out[f"{s}_{pos}"] = v
    return out


def test_the_key_scores_perfectly_against_itself(key: dict[str, Any]) -> None:
    clips = [la for la in key["layers"] if la["type"] == "video_region" and "cutout" not in la]
    vectors = _one_hot_vectors([c["slot"]["slotId"] for c in clips], len(clips))
    score = score_signatures(key, key, vectors)
    assert score.slots_matched == 76 and score.motion_dirs_true == 3
    assert score.shot_type_accuracy == score.subject_accuracy == score.color_mood_accuracy == 1.0
    assert score.motion_type_accuracy == score.motion_dir_accuracy == 1.0
    assert score.embedding_slots == 76
    assert score.embedding_self_retrieval == score.embedding_start_end_closer == 1.0
    assert signature_failures(score, load_thresholds()) == []


def test_wrong_labels_and_missing_embeddings_fail(key: dict[str, Any]) -> None:
    auto = copy.deepcopy(key)
    for la in auto["layers"]:
        if la["type"] == "video_region":
            la["slot"]["signature"].update(
                {"shotType": "detail", "subject": "food", "colorMood": "neutral",
                 "motion": {"type": "zoom", "dir": "in", "speed": "fast"}}
            )  # fmt: skip
    score = score_signatures(key, auto, {})
    assert score.shot_type_accuracy == score.subject_accuracy == 0.0
    assert score.motion_type_accuracy == score.motion_dir_accuracy == 0.0
    assert score.embedding_slots == 0
    problems = signature_failures(score, load_thresholds())
    assert any("shotType" in p for p in problems) and any("embedding" in p for p in problems)


def test_embedding_sanity_catches_swapped_frames() -> None:
    vectors = _one_hot_vectors(["a", "b", "c"], 3)
    assert embedding_sanity(vectors, ["a", "b", "c"]) == (3, 1.0, 1.0)
    vectors["a_mid"], vectors["b_mid"] = vectors["b_mid"], vectors["a_mid"]
    vectors["a_end"], vectors["c_end"] = vectors["c_end"], vectors["a_end"]
    _, retrieval, closer = embedding_sanity(vectors, ["a", "b", "c"])
    assert retrieval < 1.0 and closer < 1.0


def test_npz_reader(tmp_path: Path) -> None:
    header = b"{'descr': '<f4', 'fortran_order': False, 'shape': (2,), }"
    header += b" " * (64 - (10 + len(header) + 1) % 64) + b"\n"
    data = b"\x93NUMPY\x01\x00" + struct.pack("<H", len(header)) + header
    path = tmp_path / "e.npz"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("shot_01_mid.npy", data + struct.pack("<2f", 0.5, -2.0))
    assert read_npz(path) == {"shot_01_mid": [0.5, -2.0]}
