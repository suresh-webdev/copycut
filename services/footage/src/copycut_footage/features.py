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
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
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


def decode_command(
    src: Path,
    fps: int,
    width: int,
    meta_frames: Path,
    meta_scenes: Path,
    embed: tuple[float, int, int] | None = None,
    hwaccel: str = "",
    files: Sequence[tuple[float, int, int, Path]] = (),
) -> list[str]:
    """ffmpeg argv that decodes `src` ONCE and feeds every analysis from that one decode:
    - per-frame metadata of a `width`-px proxy at `fps` → `meta_frames`;
    - a scene-cut score for EVERY frame of the proxy (cuts need full frame rate) → `meta_scenes`;
    - with `embed` = (fps, width, height): RGB frames for the content embeddings → stdout;
    - each of `files` = (fps, width, height, file): RGB frames → that file (descriptions,
      colour statistics).
    Decoding 4K is the expensive part, so one decode instead of three is ~3x faster."""
    graph = (
        f"[0:v]split=2[proxy][big];[proxy]scale={width}:-2:flags=bilinear,split=2[p][q];"
        f"[p]fps={fps},signalstats,blurdetect,scdet=t=0:sc_pass=0,"
        f"metadata=print:file='{meta_frames}'[a];"
        f"[q]scdet=t=0:sc_pass=0,metadata=print:file='{meta_scenes}'[b]"
    )
    outputs = ["-map", "[a]", "-f", "null", "-", "-map", "[b]", "-f", "null", "-"]
    big = [*(["be"] if embed is not None else []), *(f"bf{i}" for i in range(len(files)))]
    if not big:
        graph += ";[big]nullsink"
    elif len(big) == 1:
        graph += f";[big]null[{big[0]}]"
    else:
        graph += f";[big]split={len(big)}" + "".join(f"[{b}]" for b in big)
    if embed is not None:
        e_fps, e_w, e_h = embed
        graph += f";[be]fps={e_fps},scale={e_w}:{e_h}:flags=area,format=rgb24[e]"
        outputs += ["-map", "[e]", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    for i, (f_fps, f_w, f_h, f_file) in enumerate(files):
        # eof_action=pass: a clip shorter than one sample (0.78 s at 0.5 fps) still yields its
        # last frame; without it ffmpeg gets no frame for this output and the whole decode fails
        graph += (
            f";[bf{i}]fps={f_fps}:eof_action=pass,scale={f_w}:{f_h}:flags=area,format=rgb24[f{i}]"
        )
        outputs += ["-map", f"[f{i}]", "-f", "rawvideo", "-pix_fmt", "rgb24", "-y", str(f_file)]
    accel = ["-hwaccel", hwaccel] if hwaccel else []  # falls back to software when unsupported
    return [
        "ffmpeg", "-nostdin", "-v", "error", *accel, "-i", str(src), "-an",
        "-filter_complex", graph, *outputs,
    ]  # fmt: skip


@dataclass(frozen=True, slots=True)
class Decoded:
    frames: list[FrameFeat]  # the `fps` proxy analysis
    scenes: list[FrameFeat]  # a scene score for every frame
    rgb: bytes  # embedding frames, back to back (empty without `embed`)
    files: list[bytes] = field(default_factory=list)  # frames for each of `files`, back to back


def decode(
    src: Path,
    fps: int,
    width: int,
    embed: tuple[float, int, int] | None,
    hwaccel: str,
    files: Sequence[tuple[float, int, int]] = (),
) -> Decoded:
    with tempfile.TemporaryDirectory(prefix="copycut-features-") as tmp:
        a, b = Path(tmp) / "frames.txt", Path(tmp) / "scenes.txt"
        outs = [(*f, Path(tmp) / f"frames_{i}.rgb") for i, f in enumerate(files)]
        cmd = decode_command(src, fps, width, a, b, embed, hwaccel, outs)
        out = subprocess.run(cmd, capture_output=True, check=True, timeout=ANALYZE_TIMEOUT_S)
        return Decoded(
            parse_metadata(a.read_text("utf-8", "replace")),
            parse_metadata(b.read_text("utf-8", "replace")),
            out.stdout,
            [o[3].read_bytes() if o[3].exists() else b"" for o in outs],
        )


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
