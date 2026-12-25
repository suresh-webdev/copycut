"""Which source frame stands for each Reel frame: the phone renderer against the desktop one.

    python apps/android/tools/frame_rate_fixture.py generate build/frame-rate-fixture
    python apps/android/tools/frame_rate_fixture.py check REFERENCE CANDIDATE

`generate` writes frame-numbered clips (synthetic bars only) at several frame rates, time units
and start delays, a project playing 20 Reel frames of each, and the desktop render
`reference.mp4`. Render `project.json` with the debug RenderActivity (apps/android/CLAUDE.md) and
`check` its `out.mp4`: every Reel frame must show the same source frame number.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

from copycut_media.final_render import render
from copycut_schema import validate_project

REPO = Path(__file__).resolve().parents[3]
WIDTH, HEIGHT, BITS, FPS = 640, 360, 7, 30
IN_MS, SHOT = 233, 20  # each shot: 20 Reel frames from 233 ms of its clip
# name: (frame rate, time units a second or None for the encoder's, start delay in seconds)
CLIPS: dict[str, tuple[str, str | None, float]] = {
    "r24": ("24", None, 0),
    "r25": ("25", None, 0),
    "r30": ("30", None, 0),
    "r50": ("50", None, 0),
    "r60": ("60", None, 0),
    "r2997": ("30000/1001", None, 0),
    "r25units25": ("25", "25", 0),
    "r25units50": ("25", "50", 0),
    "r24units24": ("24", "24", 0),
    "r50units50": ("50", "50", 0),
    "r30late02": ("30", "90000", 0.0002),
    "r30late4": ("30", "90000", 0.004),
    "r30late16": ("30", "90000", 0.016),
}


def ffmpeg(*args: str) -> list[str]:
    return ["ffmpeg", "-nostdin", "-v", "error", "-y", *args]


def write_clip(path: Path, rate: str, units: str | None, delay: float) -> None:
    raw = bytearray()
    dark = bytes([20]) * WIDTH
    for frame in range(120):
        band = bytearray(dark)
        for bit in range(BITS):
            if frame & (1 << bit):
                band[20 + bit * 88 : 80 + bit * 88] = bytes([235]) * 60
        raw.extend(dark * 45 + band * 271 + dark * (HEIGHT - 316))
    plain = path.with_suffix(".plain.mp4")
    subprocess.run(
        ffmpeg(
            "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{WIDTH}x{HEIGHT}", "-r", rate, "-i", "-",
            "-vf", "scale=1280:720", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", "30",
            "-bf", "2", *(["-video_track_timescale", units] if units else []), str(plain),
        ),
        input=raw, check=True,
    )  # fmt: skip
    if delay:
        subprocess.run(
            ffmpeg("-itsoffset", str(delay), "-i", str(plain), "-c", "copy",
                   "-video_track_timescale", units or "90000", str(path)),
            check=True,
        )  # fmt: skip
        plain.unlink()
    else:
        plain.rename(path)


def generate(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    assets, layers = [], []
    for i, (name, (rate, units, delay)) in enumerate(CLIPS.items()):
        write_clip(folder / f"{name}.mp4", rate, units, delay)
        num, _, den = rate.partition("/")
        fps = float(num) / float(den or 1)
        start, end = round(i * SHOT * 1000 / FPS), round((i + 1) * SHOT * 1000 / FPS)
        assets.append({
            "id": name, "kind": "video", "uri": f"{name}.mp4", "width": 1280, "height": 720,
            "durationMs": int(120 / fps * 1000), "fps": round(fps, 3),
        })  # fmt: skip
        layers.append({
            "id": f"shot_{name}", "type": "video_region", "startMs": start, "endMs": end,
            "geometry": {"fit": "cover", "keyframes": [
                {"tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1, "ease": "hold"},
            ]},
            "slot": {
                "slotId": f"slot_{name}",
                "signature": {"minContinuousMs": end - start},
                "source": {"assetId": name, "inMs": IN_MS, "outMs": IN_MS + end - start},
            },
            "effects": [],
        })  # fmt: skip
    template = json.loads((REPO / "templates/travel_v34.json").read_text())
    project = {
        "schemaVersion": template["schemaVersion"],
        "id": "frame_rate_fixture",
        "kind": "project",
        "meta": {**template["meta"], "width": 1920, "height": 1080, "fps": FPS,
                 "durationMs": layers[-1]["endMs"]},
        "background": {"type": "solid", "color": "#000000"},
        "assets": assets,
        "layers": layers,
        "provenance": template["provenance"],
        "warnings": [],
    }  # fmt: skip
    validate_project(project)
    (folder / "project.json").write_text(json.dumps(project, indent=2) + "\n")
    render(project, folder, folder / "reference.mp4", REPO / "engine/renderer")


def frame_numbers(path: Path) -> list[int]:
    raw = subprocess.check_output(
        ffmpeg("-i", str(path), "-vf", f"scale={WIDTH}:{HEIGHT}", "-an",
               "-f", "rawvideo", "-pix_fmt", "gray", "-")
    )  # fmt: skip
    return [
        sum(1 << bit for bit in range(BITS) if raw[at + WIDTH * 180 + 50 + bit * 88] > 127)
        for at in range(0, len(raw), WIDTH * HEIGHT)
    ]


def check(reference: Path, candidate: Path) -> None:
    want, got = frame_numbers(reference), frame_numbers(candidate)
    if len(want) != len(CLIPS) * SHOT or len(got) != len(want):
        raise ValueError(f"expected {len(CLIPS) * SHOT} frames: {len(want)} and {len(got)}")
    wrong = {
        name: [
            (a, b)
            for a, b in zip(
                want[i * SHOT : (i + 1) * SHOT], got[i * SHOT : (i + 1) * SHOT], strict=True
            )
            if a != b
        ]
        for i, name in enumerate(CLIPS)
    }
    wrong = {name: pairs for name, pairs in wrong.items() if pairs}
    if wrong:
        raise AssertionError(f"source frames differ (reference, candidate): {wrong}")
    print(f"{len(want)} frames, {len(CLIPS)} clips: every Reel frame shows the same source frame")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    command = parser.add_subparsers(dest="command", required=True)
    command.add_parser("generate").add_argument("folder", type=Path)
    compare = command.add_parser("check")
    compare.add_argument("reference", type=Path)
    compare.add_argument("candidate", type=Path)
    args = parser.parse_args()
    if args.command == "generate":
        generate(args.folder)
    else:
        check(args.reference, args.candidate)


if __name__ == "__main__":
    main()
