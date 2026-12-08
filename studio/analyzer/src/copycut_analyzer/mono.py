"""Black-and-white clips: footage whose colours all agree (grey, or one tint over grey).

Measured inside each clip's own box, so a coloured background around a panel does not count.
Frames that say nothing about colour (dark, washed out, under a flash, burn or cut-out) take
the state of the frames around them. A tinted grade with a coloured subject or title kept in
colour (v12, v18, v23) is not told apart from dull colour footage here.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import numpy as np

from .build import ms

TIMEOUT_S = 600


def decode(src: Path, size: tuple[int, int], small: int) -> np.ndarray:
    tall = round(small * size[1] / size[0] / 2) * 2
    raw = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", str(src),
         "-vf", f"scale={small}:{tall}:flags=area", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True, check=True, timeout=TIMEOUT_S,
    ).stdout  # fmt: skip
    return np.frombuffer(raw, np.uint8).reshape(-1, tall, small, 3)


def colour_spread(rgb: np.ndarray, cfg: dict[str, Any]) -> float | None:
    """Median distance of each lit pixel's colour from the picture's middle colour (0 = all one
    colour); None when the picture is too dark or washed out to tell."""
    x = rgb.reshape(-1, 3).astype(np.float32)
    luma = x @ np.array([0.299, 0.587, 0.114], np.float32)
    washed = (x.min(1) > cfg["grey_white"]).mean() > cfg["grey_white_share"]  # a burn or white-out
    lit = x.max(1) > cfg["grey_lit"]
    if washed or (
        lit.mean() < cfg["grey_lit_share"]
        or not cfg["grey_luma"][0] <= luma.mean() <= cfg["grey_luma"][1]
    ):
        return None
    u, v = (x[lit, 2] - luma[lit]), (x[lit, 0] - luma[lit])
    return float(np.median(np.hypot(u - np.median(u), v - np.median(v))))


def grey_frames(
    frames: np.ndarray, box: dict[str, float], cfg: dict[str, Any]
) -> list[bool | None]:
    _, h, w, _ = frames.shape
    x0, y0 = int(box["x"] * w), int(box["y"] * h)
    x1, y1 = (
        max(x0 + 1, round((box["x"] + box["w"]) * w)),
        max(y0 + 1, round((box["y"] + box["h"]) * h)),
    )
    out: list[bool | None] = []
    for frame in frames:
        spread = colour_spread(frame[y0:y1, x0:x1], cfg)
        out.append(None if spread is None else spread < cfg["grey_spread"])
    return out


def _filled(states: list[bool | None]) -> list[bool]:
    """Unknown frames take the nearest known state (the earlier one on a tie)."""
    known = [i for i, s in enumerate(states) if s is not None]
    if not known:
        return [False] * len(states)
    return [bool(states[min(known, key=lambda k: (abs(k - i), k))]) for i in range(len(states))]


def add_grey(
    template: dict[str, Any], src: Path, size: tuple[int, int], fps: int, cfg: dict[str, Any]
) -> None:
    """A `grayscale` track (held 1 while grey) on every clip that shows black-and-white footage."""
    frames = decode(src, size, cfg["grey_width"])
    layers = template["layers"]
    covered = {
        f
        for la in layers
        if la["type"] == "shape" or "cutout" in la
        for f in range(round(la["startMs"] * fps / 1000), round(la["endMs"] * fps / 1000))
    }
    for layer in layers:
        if (
            layer["type"] != "video_region"
            or "cutout" in layer
            or "grayscale" in layer.get("tracks", {})
        ):
            continue
        first, last = round(layer["startMs"] * fps / 1000), round(layer["endMs"] * fps / 1000)
        states = grey_frames(frames[first:last], layer["geometry"]["keyframes"][0], cfg)
        states = [None if first + i in covered else s for i, s in enumerate(states)]
        grey = _filled(states)
        if not any(grey):
            continue
        keys = [
            {"tMs": ms(first + i, fps) - layer["startMs"], "v": int(g), "ease": "hold"}
            for i, g in enumerate(grey)
            if i == 0 or g != grey[i - 1]
        ]
        layer.setdefault("tracks", {})["grayscale"] = keys
