"""Render a validated project to an SDR MP4 or a local preview."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path, PurePosixPath
from typing import Any

from .limits import MediaLimits
from .probe import probe

RENDER_TIMEOUT_S = 3600
FRAME_TIMEOUT_MS = 120_000
RENDER_ATTEMPTS = 2  # one retry of the whole render (per-frame retries are in the renderer)
TRANSCODE_TIMEOUT_S = 1800
SHORT_SIDE = 1080  # delivery canvas: the reference's ratio with this short side (CLAUDE.md §6)


def frame_count(duration_ms: int, fps: int) -> int:
    return int((Decimal(duration_ms) * Decimal(fps) / 1000).quantize(0, ROUND_HALF_UP))


def output_size(project: dict[str, Any]) -> tuple[int, int]:
    size = (int(project["meta"]["width"]), int(project["meta"]["height"]))
    if min(size) != SHORT_SIDE or size[0] % 2 or size[1] % 2:
        raise ValueError("project canvas is not at delivery size")
    return size


def media_path(media_dir: Path, uri: str) -> tuple[Path, Path]:
    relative = PurePosixPath(uri)
    if relative.is_absolute() or ".." in relative.parts or "://" in uri:
        raise ValueError("asset uri must be relative to the media folder")
    source = (media_dir / Path(*relative.parts)).resolve()
    root = media_dir.resolve()
    if not source.is_relative_to(root) or not source.is_file():
        raise ValueError("asset media is unavailable")
    return source, Path(*relative.parts)


def _link_or_copy(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(source, destination)
    except OSError:
        shutil.copy2(source, destination)


# HDR → SDR (BT.2408 display-light method). Built only from filters every FFmpeg build has:
# lutrgb works on integer pixels only (a float format is silently converted, which garbled the
# picture), so linear light is carried in 16-bit, scaled to HDR_PEAK_NITS.
HDR_PEAK_NITS = 1000  # PQ above this clips; HLG's nominal peak
SDR_WHITE_NITS = 203  # HDR reference white → SDR 100% (BT.2408)
TONE_KNEE = 0.75  # SDR level where the highlight roll-off starts; below it is untouched
# BT.2020 → BT.709 primaries, linear light.
_BT2020_TO_BT709 = (
    "rr=1.6605:rg=-0.5876:rb=-0.0728:"
    "gr=-0.1246:gg=1.1329:gb=-0.0083:"
    "br=-0.0182:bg=-0.1006:bb=1.1187"
)


def _tone_map_filters(hdr: str) -> str:
    e = "(val/maxval)"
    if hdr == "hlg":
        # Inverse OETF, then the OOTF (system gamma 1.2 at 1000 nits) per channel.
        scene = f"if(lte({e}\\,0.5)\\,{e}*{e}/3\\,(exp(({e}-0.55991073)/0.17883277)+0.28466892)/12)"
        relative = f"pow({scene}\\,1.2)"
    else:
        p = f"pow({e}\\,1/78.84375)"
        nits = f"10000*pow(max({p}-0.8359375\\,0)/(18.8515625-18.6875*{p})\\,1/0.1593017578125)"
        relative = f"min({nits}/{HDR_PEAK_NITS}\\,1)"
    x = f"(val/maxval*{HDR_PEAK_NITS / SDR_WHITE_NITS})"
    k = TONE_KNEE
    rolled = f"if(lte({x}\\,{k})\\,{x}\\,{k}+{1 - k}*(1-exp(-({x}-{k})/{1 - k})))"
    to_linear = f"clip({relative}*maxval\\,0\\,maxval)"
    to_sdr = f"clip(pow({rolled}\\,1/2.4)*maxval\\,0\\,maxval)"  # BT.1886 display gamma
    return (
        "scale=in_color_matrix=bt2020:in_range=auto:out_range=pc,format=gbrp16le,"
        f"lutrgb=r={to_linear}:g={to_linear}:b={to_linear},"
        f"colorchannelmixer={_BT2020_TO_BT709},"
        f"lutrgb=r={to_sdr}:g={to_sdr}:b={to_sdr},"
        "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p"
    )


def _tone_map(source: Path, destination: Path, hdr: str) -> None:
    filters = _tone_map_filters(hdr)
    destination.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-y",
            "-i",
            str(source),
            "-map",
            "0:v:0",
            "-an",
            "-vf",
            filters,
            "-c:v",
            "libx264",
            "-preset",
            "slow",
            "-crf",
            "12",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709",
            "-colorspace",
            "bt709",
            str(destination),
        ],
        check=True,
        timeout=TRANSCODE_TIMEOUT_S,
        capture_output=True,
    )


def _stage_matte(
    media_dir: Path, public_dir: Path, uri: str, count: int, limits: MediaLimits
) -> None:
    """Copy only the declared sequence; each frame uses the regular media path/probe checks."""
    if not uri or count < 1:
        raise ValueError("invalid matte sequence")
    size: tuple[int | None, int | None] | None = None
    for i in range(count):
        source, relative = media_path(media_dir, f"{uri}/{i:06d}.png")
        info = probe(source, limits)
        current = info.width, info.height
        if info.kind != "image" or info.video_codec != "png" or info.pix_fmt != "gray":
            raise ValueError("matte frame must be an 8-bit grayscale PNG")
        if size is not None and current != size:
            raise ValueError("matte frames must have the same dimensions")
        size = current
        _link_or_copy(source, public_dir / relative)


def prepare_media(project: dict[str, Any], media_dir: Path, public_dir: Path) -> int:
    hdr_count = 0
    limits = MediaLimits.load()
    for index, asset in enumerate(project.get("assets", [])):
        uri = asset.get("uri")
        if matte := asset.get("matteFrames"):
            _stage_matte(media_dir, public_dir, uri or "", matte["count"], limits)
            continue
        if not uri:
            continue
        source, relative = media_path(media_dir, uri)
        info = probe(source, limits)
        if asset.get("kind") == "video" and info.hdr != "none":
            relative = Path("tone-mapped") / f"asset-{index}.mp4"
            _tone_map(source, public_dir / relative, info.hdr)
            asset["uri"] = relative.as_posix()
            asset["hdr"] = "none"
            hdr_count += 1
        else:
            _link_or_copy(source, public_dir / relative)
    return hdr_count


# Delivery MP4 (CLAUDE.md §6) vs. the editor-export overlay: ProRes 4444 keeps the alpha channel.
_MP4_ARGS = [
    "--codec=h264",
    "--crf=16",
    "--pixel-format=yuv420p",
    "--color-space=bt709",
    "--x264-preset=slow",
    # One frame at a time: with frames rendered side by side, the first frame of a shot cut from a
    # fragmented MP4 sometimes came out as the key frame after it (two renders of one project
    # differed at a cut). Measured: travel_v10 54 s instead of 47 s, travel_v23 158 s instead of
    # 106 s.
    "--concurrency=1",
]
_PREVIEW_ARGS = [
    "--scale=0.5",
    "--codec=h264",
    "--crf=22",
    "--pixel-format=yuv420p",
    "--color-space=bt709",
    "--x264-preset=fast",
    "--concurrency=3",
]
_OVERLAY_ARGS = [
    "--codec=prores",
    "--prores-profile=4444",
    "--pixel-format=yuva444p10le",
    "--image-format=png",
]


def render_project(
    project_path: Path, media_dir: Path, output: Path, renderer_dir: Path, *, preview: bool = False
) -> None:
    loaded: dict[str, Any] = json.loads(project_path.read_text("utf-8"))
    render(loaded.get("project", loaded), media_dir, output, renderer_dir, preview=preview)


def render(
    project: dict[str, Any],
    media_dir: Path,
    output: Path,
    renderer_dir: Path,
    overlay: bool = False,
    *,
    preview: bool = False,
) -> None:
    """Render a project without mutating it. Preview uses the same canvas and media staging."""
    if overlay and preview:
        raise ValueError("preview does not support transparent overlay output")
    if preview and output.suffix.lower() != ".mp4":
        raise ValueError("preview output must be an MP4")
    project = json.loads(json.dumps(project))
    media_dir = media_dir.resolve()
    output = output.resolve()
    renderer_dir = renderer_dir.resolve()
    size = output_size(project)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="copycut-render-", dir=output.parent) as temp:
        work = Path(temp)
        public = work / "public"
        public.mkdir()
        hdr_count = prepare_media(project, media_dir, public)
        props = work / "props.json"
        props.write_text(json.dumps({"project": project, "overlay": overlay}), encoding="utf-8")
        rendered = work / ("output.mov" if overlay else "output.mp4")
        remotion = renderer_dir / "node_modules/.bin/remotion"
        cmd = [
            str(remotion),
            "render",
            "src/index.ts",
            "Project",
            str(rendered),
            f"--props={props}",
            f"--public-dir={public}",
            *(_OVERLAY_ARGS if overlay else _PREVIEW_ARGS if preview else _MP4_ARGS),
            # a 4K HEVC original can take longer than Remotion's 28 s default to decode one
            # frame (a trip clip did); waiting longer changes nothing in the output
            f"--timeout={FRAME_TIMEOUT_MS}",
            "--log=error",
        ]
        for attempt in range(1, RENDER_ATTEMPTS + 1):
            # the render is a pure function of the project, so running it again is safe
            try:
                subprocess.run(
                    cmd, cwd=renderer_dir, check=True, timeout=RENDER_TIMEOUT_S, capture_output=True
                )
                break
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                if attempt == RENDER_ATTEMPTS:
                    raise
                print(f"render: attempt {attempt} failed, retrying")
        rendered.replace(output)
    frames = frame_count(int(project["meta"]["durationMs"]), int(project["meta"]["fps"]))
    if preview:
        assets = len(project.get("assets", []))
        print(f"preview: ok assets={assets} hdr={hdr_count} frames={frames}")
        return
    print(
        f"render: ok overlay={overlay} assets={len(project.get('assets', []))} hdr={hdr_count} "
        f"frames={frames} width={size[0]} height={size[1]}"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--media", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--renderer", type=Path, required=True)
    parser.add_argument("--preview", action="store_true", help="local half-size H.264 preview")
    args = parser.parse_args()
    render_project(args.project, args.media, args.out, args.renderer, preview=args.preview)


if __name__ == "__main__":
    main()
