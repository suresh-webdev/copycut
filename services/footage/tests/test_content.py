from __future__ import annotations

import struct
import zipfile
from pathlib import Path

import pytest
import torch

from copycut_footage.config import MatchConfig
from copycut_footage.content import read_npz, similarity, slot_refs, tiles
from copycut_footage.scoring import WindowStats, score_window

CFG = MatchConfig.load()


def _npz(path: Path, vectors: dict[str, list[float]]) -> None:
    """Same layout as the analyzer's save_npz (NumPy .npy v1.0 inside a zip)."""
    with zipfile.ZipFile(path, "w") as z:
        for key, vec in vectors.items():
            header = f"{{'descr': '<f4', 'fortran_order': False, 'shape': ({len(vec)},), }}"
            head = (header + " " * (64 - (10 + len(header) + 1) % 64) + "\n").encode("latin1")
            body = struct.pack(f"<{len(vec)}f", *vec)
            z.writestr(
                f"{key}.npy", b"\x93NUMPY\x01\x00" + struct.pack("<H", len(head)) + head + body
            )


def test_reads_reference_vectors_as_unit_vectors(tmp_path: Path) -> None:
    _npz(tmp_path / "e.npz", {f"shot_01_{p}": [3.0, 4.0] for p in ("start", "mid", "end")})
    refs = read_npz(tmp_path / "e.npz")
    got = slot_refs(refs, "shot_01")
    assert got is not None and torch.allclose(got[0], torch.tensor([0.6, 0.8]))
    assert slot_refs(refs, "shot_02") is None


def test_tiles_match_the_analyzer_rule() -> None:
    wide = torch.zeros(224, 398, 3, dtype=torch.uint8)  # 16:9 frame
    assert [t.shape[1] for t in tiles(wide, 1.6, 4)] == [199, 199]
    assert len(tiles(torch.zeros(224, 224, 3, dtype=torch.uint8), 1.6, 4)) == 1


def test_similarity_uses_start_mid_end_and_ramps() -> None:
    a, b = torch.tensor([1.0, 0.0]), torch.tensor([0.0, 1.0])
    embs = [(0, a), (1000, a), (2000, b), (3000, b)]
    assert similarity(embs, 0, 1000, [a, a, a], 0.0, 1.0) == pytest.approx(1.0)
    # the window's end frame (999 ms → nearest 1000) is `a`, the reference end is `b`
    assert similarity(embs, 0, 1000, [a, a, b], 0.0, 1.0) == pytest.approx(2 / 3)
    assert similarity(embs, 2000, 3000, [a, a, a], 0.5, 0.9) == 0.0
    assert similarity([], 0, 1000, [a, a, a], 0.0, 1.0) == 0.0


def test_needs_outweigh_looks_and_every_term_is_optional() -> None:
    """ADR 0004: what the slot's edits need comes first, looks are a tie-breaker."""
    s = WindowStats(luma=120, sat=50, warmth=0, blur=2, motion=0.5, motion_spread=0)
    sig = {"motion": {"type": "static", "speed": "slow"}}
    assert score_window(sig, s, CFG, 1.0) > score_window(sig, s, CFG, 0.0) + 0.2  # looks count
    met_unlike = score_window(sig, s, CFG, similarity=0.0, needs=1.0, subject=1.0)
    unmet_alike = score_window(sig, s, CFG, similarity=1.0, needs=0.0, subject=0.0)
    assert met_unlike > unmet_alike + 0.3
    assert 0.0 <= score_window(sig, s, CFG) <= 1.0  # no content terms at all
