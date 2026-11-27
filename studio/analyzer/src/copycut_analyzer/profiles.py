"""Measurements of a reference Reel, taken with ffmpeg and returned as small byte profiles.

Instead of loading frames into Python, ffmpeg reduces every frame to a 1-pixel-wide or
1-pixel-tall strip (area averaging), so a 22 s Reel becomes a few hundred kilobytes that plain
Python can scan. Runs inside the sandboxed media workers; no extra Python dependencies.

Each profile has one entry per frame, in frame order:
- occupancy rows: per row, share of pixels that are not background (0-255)
- change rows:    per row, share of pixels that changed since the previous frame
- change columns: per column of a box, share of pixels that changed
- edge columns:   per column of a box, share of rows with a strong horizontal gradient
- mean colour:    average Y, U, V of a box
- lit share:      share of a box brighter than a level
- luma grid:      a box shrunk to a small grid of cells
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

TIMEOUT_S = 600


@dataclass(frozen=True, slots=True)
class Box:
    """Pixel rectangle in the reference frame."""

    x: int
    y: int
    w: int
    h: int

    @property
    def crop(self) -> str:
        return f"crop={self.w}:{self.h}:{self.x}:{self.y}:exact=1"


def _threshold(value: int) -> str:
    return f"lut=y='if(gt(val,{value}),255,0)'"


def _changed(pixel_change: int) -> str:
    """Filter chain marking pixels that differ from the previous frame in ANY colour channel.

    Brightness alone misses cuts between clips of different colour but equal luminance.
    """
    key = f"if(gt(val,{pixel_change}),255,0)"
    return (
        "format=gbrp,tblend=all_mode=difference,"
        f"lutrgb=r='{key}':g='{key}':b='{key}',format=gray,lut=y='if(gt(val,0),255,0)'"
    )


def _run(src: Path, graph: str, pix_fmt: str = "gray", output: tuple[str, ...] = ()) -> bytes:
    cmd = [
        "ffmpeg", "-nostdin", "-v", "error", "-i", str(src), "-map", "0:v:0", "-an",
        "-vf", graph, *output, "-f", "rawvideo", "-pix_fmt", pix_fmt, "-",
    ]  # fmt: skip
    return subprocess.run(cmd, capture_output=True, check=True, timeout=TIMEOUT_S).stdout


def _split(data: bytes, size: int) -> list[bytes]:
    return [data[i : i + size] for i in range(0, len(data) - size + 1, size)]


def _align(profile: list[bytes], frames: int, size: int) -> list[bytes]:
    """Frame-to-frame filters can emit no entry for the first frame: pad the front with zeros
    so index i always means frame i."""
    return [bytes(size)] * max(0, frames - len(profile)) + profile


def occupancy_rows(src: Path, height: int, background_luma: int) -> list[bytes]:
    graph = f"format=gray,{_threshold(background_luma)},scale=1:{height}:flags=area"
    return _split(_run(src, graph), height)


def occupancy_columns(src: Path, box: Box, background_luma: int) -> list[bytes]:
    """Per frame: share of each column of `box` that is not background (0-255)."""
    graph = f"{box.crop},format=gray,{_threshold(background_luma)},scale={box.w}:1:flags=area"
    return _split(_run(src, graph), box.w)


def change_rows(src: Path, height: int, pixel_change: int, frames: int) -> list[bytes]:
    graph = f"{_changed(pixel_change)},scale=1:{height}:flags=area"
    return _align(_split(_run(src, graph), height), frames, height)


def change_columns(src: Path, box: Box, pixel_change: int, frames: int) -> list[bytes]:
    graph = f"{box.crop},{_changed(pixel_change)},scale={box.w}:1:flags=area"
    return _align(_split(_run(src, graph), box.w), frames, box.w)


def edge_columns(src: Path, box: Box, gradient: int) -> list[bytes]:
    # horizontal derivative in both polarities (the filter clamps negatives), then added
    k = "-1 0 1 -2 0 2 -1 0 1"
    neg = "1 0 -1 2 0 -2 1 0 -1"
    graph = (
        f"{box.crop},format=gray,split[a][b];[a]convolution=0m='{k}'[p];"
        f"[b]convolution=0m='{neg}'[n];[p][n]blend=all_mode=addition,"
        f"{_threshold(gradient)},scale={box.w}:1:flags=area"
    )
    return _split(_run(src, graph), box.w)


def mean_colour(src: Path, box: Box) -> list[tuple[int, int, int]]:
    data = _run(src, f"{box.crop},format=yuv444p,scale=1:1:flags=area", "yuv444p")
    return [(data[i], data[i + 1], data[i + 2]) for i in range(0, len(data) - 2, 3)]


def luma_grid(src: Path, box: Box, cols: int, rows: int) -> list[list[float]]:
    """Per frame: the box shrunk to cols x rows luma cells (area average), row-major."""
    data = _run(src, f"{box.crop},format=gray,scale={cols}:{rows}:flags=area")
    return [[float(v) for v in cell] for cell in _split(data, cols * rows)]


def lit_share(src: Path, box: Box, luma: int) -> list[int]:
    """Per frame: share (0-255) of the box's pixels brighter than `luma`."""
    data = _run(src, f"{box.crop},format=gray,{_threshold(luma)},scale=1:1:flags=area")
    return list(data)


def frame_rgb(src: Path, frame: int, width: int, height: int) -> bytes:
    """One full frame as packed RGB bytes."""
    # one frame out: at a constant frame rate ffmpeg repeats the selected frame for every
    # frame before it (frame 600 of a 720p Reel came back as 1.6 GB of copies)
    data = _run(src, f"select=eq(n\\,{frame})", "rgb24", ("-frames:v", "1"))
    return data[: width * height * 3]


def decode_audio_bands(src: Path, sample_rate: int, edges_hz: list[float]) -> tuple[bytes, int]:
    """(interleaved signed 16-bit PCM, band count): the mono mix split at `edges_hz` into
    len(edges_hz) + 1 bands. (b"", n) when the Reel has no audio."""
    bands = len(edges_hz) + 1
    # two cascaded 2-pole filters per side give a 24 dB/octave slope between bands
    chains = []
    for i in range(bands):
        parts = []
        if i > 0:
            parts += [f"highpass=f={edges_hz[i - 1]}:poles=2"] * 2
        if i < len(edges_hz):
            parts += [f"lowpass=f={edges_hz[i]}:poles=2"] * 2
        # amerge needs every input in one fixed format
        chains.append(",".join([*parts, "aformat=sample_fmts=fltp:channel_layouts=mono"]))
    graph = (
        f"[0:a:0]aformat=channel_layouts=mono,aresample={sample_rate},asplit={bands}"
        + "".join(f"[s{i}]" for i in range(bands))
        + ";"
        + "".join(f"[s{i}]{c}[b{i}];" for i, c in enumerate(chains))
        + "".join(f"[b{i}]" for i in range(bands))
        + f"amerge=inputs={bands}[out]"
    )
    cmd = [
        "ffmpeg", "-nostdin", "-v", "error", "-i", str(src), "-filter_complex", graph,
        "-map", "[out]", "-vn", "-f", "s16le", "-",
    ]  # fmt: skip
    out = subprocess.run(cmd, capture_output=True, check=False, timeout=TIMEOUT_S)
    return (out.stdout if out.returncode == 0 else b""), bands


def masked_mean(src: Path, box: Box, mask_pgm: Path, cells: int = 32) -> list[float]:
    """Per frame: mean of (pixel x mask / 255) over `box`, where the mask is a PGM of the box size.

    Dividing by the mask's coverage gives the mean brightness under the mask. The result is
    averaged from `cells` strips to keep more precision than a single 8-bit value.
    """
    graph = (
        f"[0:v]{box.crop},format=gray[v];[1:v]format=gray[m];"
        f"[v][m]blend=all_mode=multiply,scale={cells}:1:flags=area[out]"
    )
    cmd = [
        "ffmpeg", "-nostdin", "-v", "error", "-i", str(src), "-i", str(mask_pgm),
        "-filter_complex", graph, "-map", "[out]", "-an", "-f", "rawvideo", "-pix_fmt", "gray", "-",
    ]  # fmt: skip
    data = subprocess.run(cmd, capture_output=True, check=True, timeout=TIMEOUT_S).stdout
    return [sum(chunk) / cells for chunk in _split(data, cells)]


def write_pgm(path: Path, width: int, height: int, pixels: bytes) -> None:
    path.write_bytes(b"P5\n%d %d\n255\n" % (width, height) + pixels)
