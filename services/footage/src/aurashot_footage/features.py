"""Per-frame footage features (CLAUDE.md §5.2 step 2), measured with ffmpeg only.

A small, low-frame-rate proxy of each video is analysed for brightness, colour, sharpness,
frame-to-frame change and scene-cut likelihood. Nothing here identifies people, and the proxy
is never used for rendering. Runs inside the sandboxed media workers (no network).

This is the BASELINE feature set. "Looks like the reference shot" needs an image-embedding
model and subject boxes need a detector; both are separate, not-yet-approved dependencies.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

from .candidates import Shot

_FRAME = re.compile(r"^frame:\d+\s+pts:\S+\s+pts_time:([0-9.]+)")
_VALUE = re.compile(r"^lavfi\.([A-Za-z_.]+)=(-?[0-9.]+)")
_KEYS = {
    "signalstats.YAVG": "luma",
    "signalstats.UAVG": "u",
    "signalstats.VAVG": "v",
    "signalstats.SATAVG": "sat",
    "signalstats.YDIF": "motion",
    "blur": "blur",
    "scd.score": "scene",
}
ANALYZE_TIMEOUT_S = 600


@dataclass(frozen=True, slots=True)
class FrameFeat:
    t_ms: int
    luma: float  # mean brightness, 0-255
    sat: float  # mean saturation
    warmth: float  # V - U chroma: positive reads warm (red/orange), negative cool (blue)
    blur: float  # ffmpeg blurdetect: higher is blurrier
    motion: float  # mean absolute luma change from the previous analysed frame
    scene: float  # ffmpeg scdet score 0-100: likelihood this frame starts a new shot


def analyze_command(src: Path, fps: int, width: int, ffmpeg_bin: str = "ffmpeg") -> list[str]:
    """ffmpeg argv that prints per-frame metadata for a small proxy of `src` to stdout."""
    chain = (
        f"fps={fps},scale={width}:-2:flags=bilinear,signalstats,blurdetect,"
        "scdet=t=0:sc_pass=0,metadata=print:file=-"
    )
    return [
        ffmpeg_bin, "-nostdin", "-v", "error", "-i", str(src), "-map", "0:v:0", "-an",
        "-vf", chain, "-f", "null", "-",
    ]  # fmt: skip


def parse_metadata(text: str) -> list[FrameFeat]:
    """Pure: ffmpeg `metadata=print` output → one FrameFeat per analysed frame."""
    frames: list[FrameFeat] = []
    t_ms: int | None = None
    values: dict[str, float] = {}

    def flush() -> None:
        if t_ms is None:
            return
        frames.append(
            FrameFeat(
                t_ms=t_ms,
                luma=values.get("luma", 0.0),
                sat=values.get("sat", 0.0),
                warmth=values.get("v", 128.0) - values.get("u", 128.0),
                blur=values.get("blur", 0.0),
                motion=values.get("motion", 0.0),
                scene=values.get("scene", 0.0),
            )
        )

    for line in text.splitlines():
        head = _FRAME.match(line)
        if head:
            flush()
            t_ms, values = round(float(head[1]) * 1000), {}
            continue
        item = _VALUE.match(line)
        if item and item[1] in _KEYS:
            values[_KEYS[item[1]]] = float(item[2])
    flush()
    return frames


def analyze(src: Path, fps: int, width: int) -> list[FrameFeat]:
    out = subprocess.run(
        analyze_command(src, fps, width), capture_output=True, check=True, timeout=ANALYZE_TIMEOUT_S
    )
    return parse_metadata(out.stdout.decode("utf-8", "replace"))


def scene_command(src: Path, width: int, ffmpeg_bin: str = "ffmpeg") -> list[str]:
    """ffmpeg argv that prints a scene-cut score for EVERY frame (cuts need full frame rate)."""
    chain = f"scale={width}:-2:flags=bilinear,scdet=t=0:sc_pass=0,metadata=print:file=-"
    return [
        ffmpeg_bin, "-nostdin", "-v", "error", "-i", str(src), "-map", "0:v:0", "-an",
        "-vf", chain, "-f", "null", "-",
    ]  # fmt: skip


def scene_scores(src: Path, width: int) -> list[FrameFeat]:
    out = subprocess.run(
        scene_command(src, width), capture_output=True, check=True, timeout=ANALYZE_TIMEOUT_S
    )
    return parse_metadata(out.stdout.decode("utf-8", "replace"))


def split_shots(
    asset_id: str,
    frames: list[FrameFeat],
    duration_ms: int,
    scene_threshold: float,
    min_shot_ms: int,
) -> list[Shot]:
    """Continuous shots of one asset: a new shot starts wherever the scene score spikes.

    `frames` should carry a scene score for every frame of the video, otherwise fast cuts are
    missed and a "shot" could span two different scenes. Shots shorter than `min_shot_ms`
    (flashes, single odd frames, very fast montage) are dropped rather than merged: merging
    would hide a cut inside a shot and break the continuity rule.
    """
    starts = [0] + [f.t_ms for f in frames[1:] if f.scene >= scene_threshold and f.t_ms > 0]
    bounds = [*dict.fromkeys(starts), duration_ms]
    return [Shot(asset_id, a, b) for a, b in pairwise(bounds) if b - a >= min_shot_ms]
