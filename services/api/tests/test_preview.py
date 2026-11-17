import copy
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from copycut_api.preview import _splice, changed_frames, ms_to_frame

TEMPLATE = Path(__file__).parents[3] / "templates/himachal_v1.json"


@pytest.fixture
def doc() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(TEMPLATE.read_text("utf-8"))
    return loaded


def _layer(doc: dict[str, Any], layer_id: str) -> dict[str, Any]:
    found: dict[str, Any] = next(la for la in doc["layers"] if la["id"] == layer_id)
    return found


def test_ms_to_frame_matches_the_renderer() -> None:
    # same vectors as services/renderer/src/lib/lib.test.ts
    assert [ms_to_frame(ms, 30) for ms in (625, 22000, 0)] == [19, 660, 0]
    assert ms_to_frame(500, 25) == 13


def test_text_edit_renders_only_that_text(doc: dict[str, Any]) -> None:
    new = copy.deepcopy(doc)
    _layer(new, "title_main")["text"] = "GOA"
    assert changed_frames(doc, new) == (119, 402)  # 3967 ms → 13400 ms at 30 fps


def test_moved_layer_covers_old_and_new_range(doc: dict[str, Any]) -> None:
    new = copy.deepcopy(doc)
    hero = _layer(new, "hero")  # 0 → 1067 ms
    hero["startMs"], hero["endMs"] = 2000, 3000
    assert changed_frames(doc, new) == (0, 90)


def test_nothing_visible_changed(doc: dict[str, Any]) -> None:
    new = copy.deepcopy(doc)
    new["warnings"] = []
    assert changed_frames(doc, new) == (0, 0)


@pytest.mark.parametrize(
    "edit",
    [
        lambda d: d["music"].update(offsetMs=500),  # music is the whole video
        lambda d: d["meta"].update(durationMs=20000),
        lambda d: d["background"].update(color="#101010"),
        lambda d: d["layers"].reverse(),  # order breaks zIndex ties
    ],
)
def test_anything_outside_the_layers_renders_everything(doc: dict[str, Any], edit: Any) -> None:
    new = copy.deepcopy(doc)
    edit(new)
    assert changed_frames(doc, new) is None


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_splice_replaces_exactly_the_changed_frames(tmp_path: Path) -> None:
    def clip(path: Path, color: str, frames: int) -> None:
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
             f"color=c={color}:s=64x64:r=30:d={frames / 30}", "-pix_fmt", "yuv420p", str(path)],
            check=True,
        )  # fmt: skip

    full, part, out = tmp_path / "full.mp4", tmp_path / "part.mp4", tmp_path / "out.mp4"
    clip(full, "black", 90)
    clip(part, "white", 30)
    _splice(full, part, (30, 60), 90, out)
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-f", "lavfi", f"movie={out},signalstats",
         "-show_entries", "frame_tags=lavfi.signalstats.YAVG", "-of", "csv=p=0"],
        check=True, capture_output=True, text=True,
    )  # fmt: skip
    luma = [float(v.strip(",")) for v in probe.stdout.split()]
    assert len(luma) == 90
    assert all(v < 40 for v in luma[:30] + luma[60:])
    assert all(v > 200 for v in luma[30:60])
