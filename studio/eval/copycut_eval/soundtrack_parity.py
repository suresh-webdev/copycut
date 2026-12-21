"""Local renderer check using synthetic tones, not creator media.

From the repository root:
    .venv/bin/python -m copycut_eval.soundtrack_parity build/soundtrack-parity
"""

from __future__ import annotations

import argparse
import json
import math
import struct
import subprocess
import wave
from pathlib import Path
from typing import Any

from copycut_media.final_render import render
from copycut_schema import validate_project

RATE = 48_000
FPS = 30
OFFSET_MS = 200
SOURCE_CUES_MS = (400, 700, 1000)
CUT_FRAME = 15


def _tone(path: Path) -> None:
    """Three short tone bursts, all at exact source times."""
    frames = bytearray(RATE * 2 * 2)
    for cue in SOURCE_CUES_MS:
        for i in range(RATE // 25):
            sample = int(12_000 * math.sin(2 * math.pi * i * 1000 / RATE))
            struct.pack_into("<h", frames, 2 * (cue * RATE // 1000 + i), sample)
    with wave.open(str(path), "wb") as out:
        out.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        out.writeframes(frames)


def _fixture() -> dict[str, Any]:
    return {
        "schemaVersion": "1.1",
        "id": "soundtrack_parity",
        "kind": "project",
        "provenance": {"createdBy": "hand"},
        "meta": {"durationMs": 1000, "fps": FPS, "width": 1080, "height": 1920},
        "background": {"type": "solid", "color": "#E00000"},
        "assets": [{"id": "tone", "kind": "audio", "durationMs": 2000, "uri": "tone.wav"}],
        "music": {"assetId": "tone", "offsetMs": OFFSET_MS, "beatsMs": []},
        "layers": [
            {
                "id": "switch",
                "type": "shape",
                "startMs": 500,
                "endMs": 1000,
                "zIndex": 0,
                "geometry": {"keyframes": [{"tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1}]},
                "fill": {"kind": "solid", "color": "#0000E0"},
            }
        ],
    }


def _ffmpeg(path: Path, *args: str) -> bytes:
    return subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), *args, "-"],
        check=True,
        capture_output=True,
        timeout=60,
    ).stdout


def _cue_starts(pcm: bytes) -> list[int]:
    samples = [v for (v,) in struct.iter_unpack("<h", pcm)]
    width = RATE // 100  # 10 ms bins
    active = False
    starts = []
    for i in range(0, len(samples) - width + 1, width):
        above = sum(abs(v) for v in samples[i : i + width]) / width > 1000
        if above and not active:
            starts.append(i * 1000 // RATE)
        active = above
    return starts


def measure(path: Path) -> dict[str, Any]:
    pcm = _ffmpeg(path, "-map", "0:a:0", "-ac", "1", "-ar", str(RATE), "-f", "s16le")
    rgb = _ffmpeg(path, "-map", "0:v:0", "-vf", "scale=2:2", "-pix_fmt", "rgb24", "-f", "rawvideo")
    colors = [rgb[i] < rgb[i + 2] for i in range(0, len(rgb), 12)]
    return {
        "cueStartsMs": _cue_starts(pcm),
        "firstBlueFrame": colors.index(True) if any(colors) else None,
        "stableCut": colors == [False] * CUT_FRAME + [True] * (FPS - CUT_FRAME),
        "frames": len(colors),
    }


def passes(result: dict[str, Any]) -> bool:
    expected = [cue - OFFSET_MS for cue in SOURCE_CUES_MS]
    cues = result["cueStartsMs"]
    return (
        result["stableCut"]
        and len(cues) == len(expected)
        and all(abs(a - b) <= 10 for a, b in zip(cues, expected, strict=True))
    )


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("work", type=Path)
    args = ap.parse_args()
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    _tone(work / "tone.wav")
    project = _fixture()
    validate_project(project)
    report = {}
    for label, offset in (("preview", OFFSET_MS), ("export", OFFSET_MS), ("wrong-offset", 0)):
        out = work / f"{label}.mp4"
        project["music"]["offsetMs"] = offset
        render(project, work, out, Path("engine/renderer"), preview=label == "preview")
        result = measure(out)
        report[label] = {**result, "passes": passes(result)}
    (work / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    if not report["preview"]["passes"] or not report["export"]["passes"]:
        raise SystemExit("soundtrack parity failed")
    if report["wrong-offset"]["passes"]:
        raise SystemExit("wrong-offset control unexpectedly passed")


if __name__ == "__main__":
    main()
