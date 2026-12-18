"""Trace a manually selected foreground patch before a whip. Diagnostic only."""

import argparse
import json
import os
import subprocess
from itertools import pairwise
from pathlib import Path
from typing import TypedDict, cast

import numpy as np


class Match(TypedDict):
    frame: int
    dx: int
    dy: int
    correlation: float


def track_patch(
    frames: np.ndarray,
    anchor: int,
    box: tuple[int, int, int, int],
    start: int,
    end: int,
    radius: tuple[int, int],
) -> list[Match]:
    """Match one anchored patch using normalized correlation at integer translations."""
    if frames.ndim != 3:
        raise ValueError("expected grayscale frames (time, height, width)")
    count, height, width = frames.shape
    x, y, w, h = box
    rx, ry = radius
    if not (
        0 <= start <= anchor < end <= count
        and 8 <= w <= width - x
        and 8 <= h <= height - y
        and x >= 0
        and y >= 0
        and 0 <= rx <= width
        and 0 <= ry <= height
    ):
        raise ValueError("invalid frame range, box, or search radius")

    template = frames[anchor, y : y + h, x : x + w].astype(np.float32)
    centered = template - template.mean()
    norm = float(np.linalg.norm(centered))
    if norm < 1e-4:
        raise ValueError("anchor patch has no texture")
    x0, y0 = max(0, x - rx), max(0, y - ry)
    x1, y1 = min(width, x + w + rx), min(height, y + h + ry)
    result: list[Match] = []
    for f in range(start, end):
        # Score bounded windows, with row batches to bound temporary memory.
        windows = np.lib.stride_tricks.sliding_window_view(frames[f, y0:y1, x0:x1], (h, w))
        best_score, best_x, best_y = -2.0, x, y
        for row, batch in enumerate(windows):
            content = batch.astype(np.float32)
            content -= content.mean(axis=(1, 2), keepdims=True)
            length = np.linalg.norm(content, axis=(1, 2)) * norm
            scores = np.sum(content * centered, axis=(1, 2)) / np.maximum(length, 1e-8)
            col = int(np.argmax(scores))
            if float(scores[col]) > best_score:
                best_score, best_x, best_y = float(scores[col]), x0 + col, y0 + row
        result.append(dict(frame=f, dx=best_x - x, dy=best_y - y, correlation=round(best_score, 3)))
    return result


def rise_span(matches: list[Match], anchor: int) -> list[int] | None:
    """Identify a multi-step rise connected to the anchor, allowing a later hold."""
    earlier = [m for m in matches if m["frame"] <= anchor]
    if not earlier or earlier[-1]["frame"] != anchor:
        return None
    track: list[Match] = []
    next_frame = anchor
    for row in reversed(earlier):
        if row["frame"] != next_frame or row["correlation"] < 0.70 or abs(row["dx"]) > 5:
            break
        track.append(row)
        next_frame -= 1
    ordered = list(reversed(track))
    steps = [(a["frame"], b["frame"], a["dy"] - b["dy"]) for a, b in pairwise(ordered)]
    rising = [(a, b) for a, b, drop in steps if drop >= 5]
    if not rising or len(rising) < 2 or sum(drop for _, _, drop in steps) < 12:
        return None
    if any(drop < -8 for _, _, drop in steps):
        return None
    return [rising[0][0], rising[-1][1]]


def decode_gray(path: Path) -> np.ndarray:
    raw = subprocess.check_output(
        [
            os.environ.get("FFMPEG", "ffmpeg"),
            "-v",
            "error",
            "-i",
            str(path),
            "-vf",
            "fps=30,scale=320:180",
            "-pix_fmt",
            "gray",
            "-f",
            "rawvideo",
            "pipe:1",
        ]
    )
    return cast(np.ndarray, np.frombuffer(raw, dtype=np.uint8).reshape(-1, 180, 320))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("--anchor", type=int, required=True, help="visible subject frame")
    parser.add_argument("--box", type=int, nargs=4, required=True, metavar=("X", "Y", "W", "H"))
    parser.add_argument("--start", type=int, required=True)
    parser.add_argument("--end", type=int, required=True, help="exclusive end frame")
    args = parser.parse_args()
    x, y, w, h = args.box
    try:
        matches = track_patch(
            decode_gray(args.reference), args.anchor, (x, y, w, h), args.start, args.end, (12, 70)
        )
    except (OSError, subprocess.CalledProcessError, ValueError) as exc:
        parser.error(str(exc))
    print(
        json.dumps(
            {
                "reference": args.reference.name,
                "anchor": args.anchor,
                "box": args.box,
                "riseSpan": rise_span(matches, args.anchor),
                "matches": matches,
            }
        )
    )


if __name__ == "__main__":
    main()
