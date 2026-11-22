"""Local RGB sampling and same-frame previews for the footage grader."""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from .colour import RGB

if TYPE_CHECKING:
    from .grade import GradeConfig

FFMPEG_TIMEOUT_S = 120


def read_pixels(src: Path, in_ms: int, out_ms: int, cfg: GradeConfig) -> list[RGB]:
    """Small RGB frames of one interval, sampled evenly (at least one frame)."""
    dur_s = max((out_ms - in_ms) / 1000, 0.04)
    fps = max(cfg.sample_fps, 1.5 / dur_s)
    chain = f"fps={fps:.4f},scale={cfg.sample_width}:-2:flags=area,format=rgb24"
    cmd = [
        "ffmpeg", "-nostdin", "-v", "error", "-ss", f"{in_ms / 1000:.3f}", "-i", str(src),
        "-t", f"{dur_s:.3f}", "-map", "0:v:0", "-an", "-vf", chain, "-f", "rawvideo", "-",
    ]  # fmt: skip
    raw = subprocess.run(cmd, capture_output=True, check=True, timeout=FFMPEG_TIMEOUT_S).stdout
    return [(raw[i] / 255, raw[i + 1] / 255, raw[i + 2] / 255) for i in range(0, len(raw) - 2, 3)]


def write_still(src: Path, t_ms: int, transform: Callable[[RGB], RGB], out: Path) -> None:
    """Show the same source frame before (left) and after (right) the correction and look."""
    width = 360
    cmd = [
        "ffmpeg", "-nostdin", "-v", "error", "-ss", f"{t_ms / 1000:.3f}", "-i", str(src),
        "-frames:v", "1", "-vf", f"scale={width}:-2,format=rgb24", "-f", "rawvideo", "-",
    ]  # fmt: skip
    raw = subprocess.run(cmd, capture_output=True, check=True, timeout=FFMPEG_TIMEOUT_S).stdout
    height = len(raw) // (3 * width)
    if height == 0:
        return  # moment past the end of the file: nothing to show
    after = bytearray(len(raw))
    for i in range(0, width * height * 3, 3):
        result = transform((raw[i] / 255, raw[i + 1] / 255, raw[i + 2] / 255))
        after[i : i + 3] = bytes(round(v * 255) for v in result)
    rows = b"".join(
        raw[y * width * 3 : (y + 1) * width * 3] + after[y * width * 3 : (y + 1) * width * 3]
        for y in range(height)
    )
    enc = [
        "ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{2 * width}x{height}", "-i", "-", "-frames:v", "1", "-pix_fmt", "yuvj420p",
        str(out),
    ]  # fmt: skip
    subprocess.run(enc, input=rows, check=True, timeout=FFMPEG_TIMEOUT_S)
