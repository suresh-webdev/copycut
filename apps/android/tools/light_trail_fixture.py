"""Compare the V19 light-trail render from a debug Android build with a desktop control."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from copycut_media.final_render import render
from copycut_schema import validate_project

REPO = Path(__file__).resolve().parents[3]
WIDTH, HEIGHT, FPS, FRAMES = 640, 480, 30, 30
FIRST, END = 6, 20
DELIVERY = (1440, 1080)


def generate(folder: Path) -> None:
    """Keep the authored geometry/tracks, using a uniform background to expose screen blending."""
    folder.mkdir(parents=True, exist_ok=True)
    template = json.loads((REPO / "templates/travel_v19.json").read_text())
    trail = next(layer for layer in template["layers"] if layer["id"] == "headlamp_trail")
    if trail["endMs"] - trail["startMs"] != 466:
        raise ValueError("authored trail duration changed; review the frame range")
    trail.update(startMs=200, endMs=666)
    project = {
        **template,
        "id": "light_trail_fixture",
        "kind": "project",
        "meta": {
            **template["meta"],
            "width": DELIVERY[0],
            "height": DELIVERY[1],
            "durationMs": 1000,
        },
        "background": {"type": "solid", "color": "#8B7050"},
        "assets": [],
        "layers": [trail],
    }
    validate_project(project)
    (folder / "project.json").write_text(json.dumps(project, indent=2) + "\n")
    render(project, folder, folder / "reference.mp4", REPO / "engine/renderer")


def video(path: Path) -> NDArray[np.int16]:
    probe = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_frames", "-show_streams", "-show_entries",
        "stream=codec_type,width,height:frame=best_effort_timestamp_time",
        "-of", "json", str(path),
    ]))  # fmt: skip
    streams = probe["streams"]
    if [stream["codec_type"] for stream in streams] != ["video"]:
        raise ValueError(f"{path.name}: expected only a video stream")
    if (streams[0]["width"], streams[0]["height"]) != DELIVERY:
        raise ValueError(f"{path.name}: unexpected frame size")
    times = [float(frame["best_effort_timestamp_time"]) for frame in probe["frames"]]
    if len(times) != FRAMES or any(abs(pts - i / FPS) > 0.001 for i, pts in enumerate(times)):
        raise ValueError(f"{path.name}: unexpected frame count or timestamps")
    raw = subprocess.check_output([
        "ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-an",
        "-vf", f"scale={WIDTH}:{HEIGHT}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ])  # fmt: skip
    return np.frombuffer(raw, dtype=np.uint8).reshape(FRAMES, HEIGHT, WIDTH, 3).astype(np.int16)


def check(reference: Path, candidate: Path) -> None:
    ref, actual = video(reference), video(candidate)
    ref_delta, actual_delta = ref - ref[0], actual - actual[0]
    if float(np.median(np.abs(ref[0] - actual[0]))) > 10:
        raise ValueError("background colour differs before the effect")
    ref_masks = np.max(ref_delta, axis=-1) > 22
    actual_masks = np.max(actual_delta, axis=-1) > 22
    for name, masks in (("reference", ref_masks), ("candidate", actual_masks)):
        active = np.flatnonzero(masks.sum(axis=(1, 2)) >= 8).tolist()
        if active != list(range(FIRST, END)):
            raise ValueError(f"{name}: unexpected active frames {active}")
    overlaps, colour_errors = [], []
    for i in range(FIRST, END):
        ref_mask, actual_mask = ref_masks[i], actual_masks[i]
        overlaps.append((ref_mask & actual_mask).sum() / (ref_mask | actual_mask).sum())
        core = ref_mask & actual_mask & (np.max(ref_delta[i], axis=-1) > 42)
        if core.any():
            colour_errors.append(
                float(np.median(np.abs(ref_delta[i][core] - actual_delta[i][core])))
            )
    overlap = float(min(overlaps))
    if overlap < 0.74:
        raise ValueError(f"trail position/shape differs: worst frame IoU {overlap:.3f}")
    colour = float(np.median(colour_errors)) if colour_errors else float("inf")
    if colour > 8:
        raise ValueError(f"trail colour or screen blend differs: median delta error {colour:.2f}")
    print(f"14 frames, worst trail overlap {overlap:.3f}; median RGB delta error {colour:.2f}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("generate").add_argument("folder", type=Path)
    compare = commands.add_parser("check")
    compare.add_argument("reference", type=Path)
    compare.add_argument("candidate", type=Path)
    args = parser.parse_args()
    if args.command == "generate":
        generate(args.folder)
    else:
        check(args.reference, args.candidate)


if __name__ == "__main__":
    main()
