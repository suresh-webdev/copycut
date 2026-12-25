"""Measure light, sharpness, cuts and camera motion from one FFmpeg decode."""

from __future__ import annotations

import re
import subprocess
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from itertools import pairwise
from pathlib import Path
from typing import BinaryIO

import numpy as np
from numpy.typing import NDArray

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
EXACT_AREA = "area+accurate_rnd+full_chroma_int"  # looks frames: see `decode_command`


@dataclass(frozen=True, slots=True)
class FrameFeat:
    t_ms: int
    luma: float  # mean brightness, 0-255
    sat: float  # mean saturation
    warmth: float  # V - U chroma: positive reads warm (red/orange), negative cool (blue)
    blur: float  # ffmpeg blurdetect: higher is blurrier
    motion: float  # mean absolute luma change from the previous analysed frame
    scene: float  # ffmpeg scdet score 0-100: likelihood this frame starts a new shot
    cam_dx: float = 0.0  # displacement of picture content, as a fraction of source width
    cam_dy: float = 0.0  # fraction of source height
    shake: float | None = None  # high-pass camera path, in % of frame width per second
    subject_motion: float | None = None  # residual luma difference after alignment


def decode_command(
    src: Path,
    fps: int,
    width: int,
    meta_frames: Path,
    meta_scenes: Path,
    embed: tuple[float, int, int] | None = None,
    hwaccel: str = "",
    files: Sequence[tuple[float, int, int, Path]] = (),
    camera: Path | None = None,
) -> list[str]:
    """ffmpeg argv that decodes `src` ONCE and feeds every analysis from that one decode:
    - per-frame metadata of a `width`-px proxy at `fps` → `meta_frames`;
    - a scene-cut score for EVERY frame of the proxy (cuts need full frame rate) → `meta_scenes`;
    - with `embed` = (fps, width, height): RGB frames for the content embeddings → stdout;
    - each of `files` = (fps, width, height, file): RGB frames → that file (descriptions,
      colour statistics).
    Decoding 4K is the expensive part, so one decode instead of three is ~3x faster."""
    measured = "split=2[m][camera];[m]" if camera is not None else "null,"
    graph = (
        f"[0:v]split=2[proxy][big];[proxy]scale={width}:-2:flags=bilinear,split=2[p][q];"
        f"[p]fps={fps},{measured}signalstats,blurdetect,scdet=t=0:sc_pass=0,"
        f"metadata=print:file='{meta_frames}'[a];"
        f"[q]scdet=t=0:sc_pass=0,metadata=print:file='{meta_scenes}'[b]"
    )
    outputs = ["-map", "[a]", "-f", "null", "-", "-map", "[b]", "-f", "null", "-"]
    if camera is not None:
        graph += ";[camera]format=gray[c]"
        outputs += ["-map", "[c]", "-f", "yuv4mpegpipe", "-y", str(camera)]
    big = [*(["be"] if embed is not None else []), *(f"bf{i}" for i in range(len(files)))]
    if not big:
        graph += ";[big]nullsink"
    elif len(big) == 1:
        graph += f";[big]null[{big[0]}]"
    else:
        graph += f";[big]split={len(big)}" + "".join(f"[{b}]" for b in big)
    if embed is not None:
        e_fps, e_w, e_h = embed
        # accurate_rnd+full_chroma_int: swscale's default yuv -> rgb24 comes out ~2 levels dark
        # and shares one colour sample between two pixels; a phone computes the exact values
        graph += f";[be]fps={e_fps},scale={e_w}:{e_h}:flags={EXACT_AREA},format=rgb24[e]"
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
    *,
    camera_smooth_ms: int | None = None,
    scene_threshold: float = 12.0,
) -> Decoded:
    with tempfile.TemporaryDirectory(prefix="copycut-features-") as tmp:
        a, b = Path(tmp) / "frames.txt", Path(tmp) / "scenes.txt"
        outs = [(*f, Path(tmp) / f"frames_{i}.rgb") for i, f in enumerate(files)]
        camera = Path(tmp) / "camera.y4m" if camera_smooth_ms is not None else None
        cmd = decode_command(src, fps, width, a, b, embed, hwaccel, outs, camera)
        out = subprocess.run(cmd, capture_output=True, check=True, timeout=ANALYZE_TIMEOUT_S)
        frames = parse_metadata(a.read_text("utf-8", "replace"))
        scenes = parse_metadata(b.read_text("utf-8", "replace"))
        if camera is not None and camera_smooth_ms is not None:
            cuts = [f.t_ms for f in scenes[1:] if f.scene >= scene_threshold]
            with camera.open("rb") as stream:
                frames = camera_features(stream, frames, cuts, fps, camera_smooth_ms)
        return Decoded(
            frames,
            scenes,
            out.stdout,
            [o[3].read_bytes() if o[3].exists() else b"" for o in outs],
        )


def smooth_path(path: NDArray[np.float64], radius: int) -> NDArray[np.float64]:
    """Centred average with linear endpoint padding so a constant-speed pan stays smooth."""
    radius = min(radius, (len(path) - 1) // 2)
    if radius <= 0:
        return path.copy()
    padded = np.pad(path, ((radius, radius), (0, 0)), mode="reflect", reflect_type="odd")
    sums = np.vstack((np.zeros((1, path.shape[1])), padded.cumsum(axis=0)))
    size = 2 * radius + 1
    return (sums[size:] - sums[:-size]) / size


def camera_features(
    stream: BinaryIO, frames: list[FrameFeat], cuts: list[int], fps: int, smooth_ms: int
) -> list[FrameFeat]:
    """Phase-correlate consecutive grayscale frames and measure the residual on their overlap.

    Keep a frame pair in memory. Cut boundaries reset the path and never add subject energy.
    Hann taper suppresses frame edges. A three-point peak fit gives subpixel displacement.
    """
    tags = stream.readline().split()
    if not tags or tags[0] != b"YUV4MPEG2":
        raise ValueError("missing camera proxy header")
    w = int(next(tag[1:] for tag in tags if tag[:1] == b"W"))
    h = int(next(tag[1:] for tag in tags if tag[:1] == b"H"))
    taper = np.outer(np.hanning(h), np.hanning(w)).astype(np.float32)
    steps: list[tuple[float, float, float]] = []
    starts = [0]
    old = old_fft = None
    cut_index = 0
    for i, frame in enumerate(frames):
        if not stream.readline().startswith(b"FRAME"):
            raise ValueError("missing camera proxy frame")
        image = np.frombuffer(stream.read(w * h), dtype=np.uint8).reshape(h, w).astype(np.float32)
        spectrum = np.fft.rfft2((image - image.mean()) * taper)
        cut = cut_index < len(cuts) and cuts[cut_index] <= frame.t_ms
        while cut_index < len(cuts) and cuts[cut_index] <= frame.t_ms:
            cut_index += 1
        if old is None or old_fft is None or cut:
            steps.append((0.0, 0.0, 0.0))
            if i:
                starts.append(i)
        else:
            cross = spectrum * old_fft.conj()
            corr = np.fft.irfft2(cross / np.maximum(np.abs(cross), 1e-8), s=(h, w), axes=(0, 1))
            y, x = np.unravel_index(int(corr.argmax()), corr.shape)
            centre = corr[y, x]

            def subpixel(a: float, b: float, peak: float = centre) -> float:
                denom = 2 * (a + b - 2 * peak)
                return float(np.clip((a - b) / denom, -0.5, 0.5)) if denom else 0.0

            dx = float((x + w // 2) % w - w // 2) + subpixel(
                corr[y, (x - 1) % w], corr[y, (x + 1) % w]
            )
            dy = float((y + h // 2) % h - h // 2) + subpixel(
                corr[(y - 1) % h, x], corr[(y + 1) % h, x]
            )
            ix, iy = round(dx), round(dy)
            prev = old[max(0, -iy) : min(h, h - iy), max(0, -ix) : min(w, w - ix)]
            curr = image[max(0, iy) : min(h, h + iy), max(0, ix) : min(w, w + ix)]
            steps.append((dx / w, dy / h, float(np.abs(curr - prev).mean())))
        old, old_fft = image, spectrum
    result = []
    for lo, hi in pairwise([*starts, len(frames)]):
        values = np.array(steps[lo:hi], dtype=np.float64).reshape(-1, 3)
        path = np.cumsum(values[:, :2] * [1, h / w], axis=0)
        shake = np.linalg.norm(path - smooth_path(path, round(fps * smooth_ms / 2000)), axis=1)
        for frame, (dx, dy, residual), sample in zip(frames[lo:hi], values, shake, strict=True):
            result.append(
                replace(
                    frame,
                    cam_dx=float(dx),
                    cam_dy=float(dy),
                    shake=float(sample * fps * 100),
                    subject_motion=float(residual),
                )
            )
    return result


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
