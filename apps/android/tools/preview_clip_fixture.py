"""Generate or check the debug preview clip fixture (synthetic content only)."""

import argparse
import json
import subprocess
from pathlib import Path

WIDTH, HEIGHT = 640, 360
FRAMES = range(22, 52)  # 733-1733 ms on the 30-fps source


def ffmpeg(*args: str) -> list[str]:
    return ["ffmpeg", "-nostdin", "-v", "error", *args]


def generate(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    landscape = folder / "landscape.mp4"
    images = bytearray()
    for frame in range(60):
        band = bytearray([20]) * WIDTH
        for bit in range(6):
            if frame & (1 << bit):
                x = 30 + bit * 100
                band[x : x + 71] = bytes([235]) * 71
        dark = bytes([20]) * WIDTH
        images.extend(dark * 45 + band * 271 + dark * (HEIGHT - 316))
    subprocess.run(
        ffmpeg(
            "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{WIDTH}x{HEIGHT}",
            "-r", "30", "-i", "-", "-f", "lavfi", "-i", "sine=500:duration=2",
            "-vf", "scale=1280:720", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", "30",
            "-c:a", "aac",
            "-shortest", str(landscape),
        ),
        input=images, check=True,
    )  # fmt: skip
    subprocess.run(
        ffmpeg(
            "-y", "-display_rotation", "90", "-i", str(landscape),
            "-c", "copy", str(folder / "portrait.mp4"),
        ),
        check=True,
    )  # fmt: skip


def check(path: Path, portrait: bool) -> None:
    streams = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)
    ]))["streams"]  # fmt: skip
    if [s["codec_type"] for s in streams] != ["video"]:
        raise ValueError("unexpected audio or additional track")
    video = streams[0]
    if video["codec_name"] != "h264":
        raise ValueError("expected H.264 video")
    rotation = next((s.get("rotation", 0) for s in video.get("side_data_list", [])), 0)
    size = video["width"], video["height"]
    if rotation % 180:
        size = size[::-1]
    if size != ((540, 960) if portrait else (960, 540)):
        raise ValueError(f"unexpected upright size: {size}")
    frames = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "v:0", "-show_frames",
        "-show_entries", "frame=best_effort_timestamp_time", "-of", "json", str(path),
    ]))["frames"]  # fmt: skip
    times = [float(f["best_effort_timestamp_time"]) for f in frames]
    if len(times) != len(FRAMES) or any(abs(time - i / 30) > 0.001 for i, time in enumerate(times)):
        raise ValueError("unexpected preview frame count or presentation timestamps")
    checks = ("transpose=clock,",) if portrait else ("",)
    recovered = []
    for transform in checks:
        raw = subprocess.check_output(ffmpeg(
            "-i", str(path), "-vf", f"{transform}scale={WIDTH}:{HEIGHT}",
            "-an", "-f", "rawvideo", "-pix_fmt", "gray", "-",
        ))  # fmt: skip
        stride = WIDTH * HEIGHT
        ids = [
            sum(1 << bit for bit in range(6) if raw[start + WIDTH * 180 + 65 + bit * 100] > 127)
            for start in range(0, len(raw), stride)
        ]
        if ids == list(FRAMES):
            print(f"{path.name}: {len(ids)} silent frames, exact source IDs {ids[0]}-{ids[-1]}")
            return
        recovered.append(ids)
    raise AssertionError(f"Expected source IDs {list(FRAMES)}; decoded {recovered}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    command = parser.add_subparsers(dest="command", required=True)
    command.add_parser("generate").add_argument("folder", type=Path)
    validate = command.add_parser("check")
    validate.add_argument("file", type=Path)
    validate.add_argument("--portrait", action="store_true")
    args = parser.parse_args()
    if args.command == "generate":
        generate(args.folder)
    else:
        check(args.file, args.portrait)


if __name__ == "__main__":
    main()
