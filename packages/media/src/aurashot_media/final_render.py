"""Render a validated project to a delivery-quality SDR MP4."""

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
TRANSCODE_TIMEOUT_S = 1800
OUTPUT_SIZES = frozenset({(1080, 1920), (1920, 1080), (1080, 1080), (1080, 1350)})


def frame_count(duration_ms: int, fps: int) -> int:
    return int((Decimal(duration_ms) * Decimal(fps) / 1000).quantize(0, ROUND_HALF_UP))


def output_size(project: dict[str, Any]) -> tuple[int, int]:
    size = (int(project["meta"]["width"]), int(project["meta"]["height"]))
    if size not in OUTPUT_SIZES:
        raise ValueError("project output size is not a supported delivery format")
    return size


def _media_path(media_dir: Path, uri: str) -> tuple[Path, Path]:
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


def _tone_map(source: Path, destination: Path, hdr: str) -> None:
    if hdr == "hlg":
        linear = "if(lte(val\\,0.5)\\,val*val/3\\,(exp((val-0.55991073)/0.17883277)+0.28466892)/12)"
    else:
        linear = (
            "pow(max((pow(val\\,1/78.84375)-0.8359375)/"
            "(18.8515625-18.6875*pow(val\\,1/78.84375))\\,0)\\,"
            "1/0.1593017578125)"
        )
    filters = (
        f"format=gbrpf32le,lutrgb=r={linear}:g={linear}:b={linear},"
        "setparams=color_primaries=bt2020:color_trc=linear:colorspace=gbr,"
        "tonemap=mobius:desat=0,"
        "colorspace=primaries=bt709:trc=bt709:space=bt709:range=tv,format=yuv420p"
    )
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


def prepare_media(project: dict[str, Any], media_dir: Path, public_dir: Path) -> int:
    hdr_count = 0
    limits = MediaLimits.load()
    for index, asset in enumerate(project.get("assets", [])):
        uri = asset.get("uri")
        if not uri:
            continue
        source, relative = _media_path(media_dir, uri)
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


def render_project(project_path: Path, media_dir: Path, output: Path, renderer_dir: Path) -> None:
    project_path = project_path.resolve()
    media_dir = media_dir.resolve()
    output = output.resolve()
    renderer_dir = renderer_dir.resolve()
    loaded: dict[str, Any] = json.loads(project_path.read_text("utf-8"))
    project: dict[str, Any] = loaded.get("project", loaded)
    size = output_size(project)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="aurashot-render-", dir=output.parent) as temp:
        work = Path(temp)
        public = work / "public"
        public.mkdir()
        hdr_count = prepare_media(project, media_dir, public)
        props = work / "props.json"
        props.write_text(json.dumps({"project": project}), encoding="utf-8")
        rendered = work / "output.mp4"
        remotion = renderer_dir / "node_modules/.bin/remotion"
        subprocess.run(
            [
                str(remotion),
                "render",
                "src/index.ts",
                "Project",
                str(rendered),
                f"--props={props}",
                f"--public-dir={public}",
                "--codec=h264",
                "--crf=16",
                "--pixel-format=yuv420p",
                "--color-space=bt709",
                "--x264-preset=slow",
                "--log=error",
            ],
            cwd=renderer_dir,
            check=True,
            timeout=RENDER_TIMEOUT_S,
            capture_output=True,
        )
        rendered.replace(output)
    frames = frame_count(int(project["meta"]["durationMs"]), int(project["meta"]["fps"]))
    print(
        f"render: ok assets={len(project.get('assets', []))} hdr={hdr_count} "
        f"frames={frames} width={size[0]} height={size[1]}"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--media", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--renderer", type=Path, required=True)
    args = parser.parse_args()
    render_project(args.project, args.media, args.out, args.renderer)


if __name__ == "__main__":
    main()
