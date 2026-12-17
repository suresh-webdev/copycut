"""Read draft mask inputs through the same PNG-producing desktop renderer as playback."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image

from .rise_draft import Json, link_media, ms
from .rise_subject import FrameReader, H, W


def sampling_project(offset: int, count: int, size: tuple[int, int] = (W, H)) -> Json:
    """Play the source window without styling, using the renderer's source clock."""
    width, height = size
    duration = ms(count)
    return {
        "schemaVersion": "1.1",
        "id": "subject_rise_sample",
        "kind": "project",
        "meta": {
            "fps": 30,
            "durationMs": duration,
            "width": width,
            "height": height,
            "styleFamily": "test",
        },
        "provenance": {"createdBy": "analyzer"},
        "background": {"type": "solid", "color": "#000000"},
        "assets": [
            {
                "id": "source",
                "kind": "video",
                "uri": "source.mp4",
                "durationMs": ms(offset + count),
                "width": width,
                "height": height,
            }
        ],
        "layers": [
            {
                "id": "sample",
                "type": "video_region",
                "startMs": 0,
                "endMs": duration,
                "zIndex": 0,
                "geometry": {
                    "fit": "cover",
                    "keyframes": [{"tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1}],
                },
                "slot": {
                    "slotId": "sample",
                    "signature": {"minContinuousMs": duration},
                    "source": {
                        "assetId": "source",
                        "inMs": ms(offset),
                        "outMs": ms(offset + count),
                    },
                },
            }
        ],
    }


def make_frame_reader(
    work: Path, browser: Path | None, size: tuple[int, int] = (W, H)
) -> FrameReader:
    root = Path(__file__).resolve().parents[3] / "engine" / "renderer"
    remotion = root / "node_modules/.bin/remotion"
    candidates = [
        Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
        *(Path(p) for name in ("google-chrome", "chromium") if (p := shutil.which(name))),
    ]
    chrome = browser or next((c for c in candidates if c.is_file()), None)

    def read(path: Path, offset: int, count: int) -> np.ndarray | None:
        if not chrome or not chrome.is_file() or not remotion.is_file():
            return None
        with TemporaryDirectory(prefix=".rise-frames-", dir=work) as tmp:
            here = Path(tmp).resolve()
            public = here / "public"
            link_media(path, public / "source.mp4")
            props = here / "props.json"
            props.write_text(json.dumps({"project": sampling_project(offset, count, size)}))
            output = here / "frames"
            subprocess.run(
                [
                    str(remotion),
                    "render",
                    "src/index.ts",
                    "Project",
                    "--sequence",
                    "--image-format=png",
                    f"--output={output}",
                    f"--props={props}",
                    f"--public-dir={public}",
                    f"--browser-executable={chrome.resolve()}",
                    "--concurrency=1",
                    "--log=error",
                ],
                cwd=root,
                capture_output=True,
                timeout=90,
                check=True,
            )
            files = sorted(output.glob("*.png"), key=lambda p: int(p.stem.split("-")[-1]))
            if len(files) != count:
                return None
            frames = []
            for file in files:
                with Image.open(file) as image:
                    frames.append(np.asarray(image.convert("RGB")))
            return np.stack(frames)

    return read
