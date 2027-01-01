"""Verify the single offline test installer against the local source reels."""

import sys
from pathlib import Path
from subprocess import check_output
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[3]


def verify(apk: Path) -> None:
    templates = sorted((ROOT / "templates").glob("*.json"))
    if not templates:
        raise ValueError("Missing templates")
    with ZipFile(apk) as package:
        for doc in templates:
            key = doc.stem
            video = "template" if key == "himachal_v1" else key.removeprefix("travel_")
            src = doc.parent / "videos" / f"{video}.mp4"
            if package.read(f"assets/{key}.mp4") != src.read_bytes():
                raise ValueError(f"Preview differs from {video}")
            for asset in [
                f"{key}.jpg",
                f"templates/{doc.name}",
                f"music/{key}.m4a",
                f"templates/{key}.npz",
            ]:
                if not package.getinfo(f"assets/{asset}").file_size:
                    raise ValueError(f"Empty {asset}")
            pcm = check_output(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-xerror",
                    "-i",
                    str(src),
                    "-map",
                    "0:a:0",
                    "-ac",
                    "1",
                    "-ar",
                    "8000",
                    "-f",
                    "s16le",
                    "-",
                ]
            )
            if max(memoryview(pcm).cast("h"), default=0) <= 100:
                raise ValueError(f"No audible track in {key}")
        for part in ["looks", "cutouts/enc", "cutouts/first", "cutouts/track"]:
            if not package.getinfo(f"assets/models/{part}.onnx").file_size:
                raise ValueError(f"Missing {part}")
        corrupt = package.testzip()
        if corrupt:
            raise ValueError(f"Corrupt entry {corrupt}")
    print(f"Verified {len(templates)} original previews, audio, template assets and four models")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
