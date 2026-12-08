"""Fades to black and bars closing to the middle: both shrink the measured band, differently."""

from __future__ import annotations

from typing import Any

import torch

from .build import add_preset, footage_box, ms
from .layout import Band


def fade_to_black(
    raw: list[Band | None], light: list[float], cfg: dict[str, Any]
) -> tuple[int, int] | None:
    """Frames [start, end) of a closing fade, from `light` (each frame's bright level).

    A fade dims the whole picture while it still fills the screen; closing bars leave what
    is left of the picture as bright as before.
    """
    end = len(light)
    while end > 1 and light[end - 2] <= light[end - 1]:  # the black tail
        end -= 1
    start = end - 1
    while start > 0 and light[start - 1] > light[start]:
        start -= 1
    rest = raw[start]
    if rest is None or end - start < cfg["fade_out_min_frames"]:
        return None
    full = cfg["fade_out_full"] * (rest[1] - rest[0])
    dim_and_open = any(
        light[f] <= cfg["fade_out_level"] * light[start] and b[1] - b[0] >= full
        for f in range(start, end)
        if (b := raw[f]) is not None
    )
    return (start, len(light)) if dim_and_open else None


def hold_fade(
    raw: list[Band | None], luma: torch.Tensor, cfg: dict[str, Any]
) -> tuple[tuple[int, int] | None, list[Band | None]]:
    """(the closing fade, the band with it undone), from the frames' luma grids."""
    light = luma.flatten(1).float().quantile(0.95, dim=1).tolist()[: len(raw)]
    fade = fade_to_black(raw, light, cfg)
    return fade, hold(raw, fade) if fade else raw


def hold(raw: list[Band | None], fade: tuple[int, int]) -> list[Band | None]:
    """Dim rows read as background: the band stays where it was when the fade began."""
    start, end = fade
    return [raw[start] if start <= f < end and b is not None else b for f, b in enumerate(raw)]


def add_fade(template: dict[str, Any], fade: tuple[int, int] | None, fps: int) -> None:
    if fade is None:
        return
    at = ms(fade[0], fps)
    for layer in template["layers"]:
        if layer["type"] == "video_region" and layer["startMs"] <= at < layer["endMs"]:
            add_preset(layer, "fade_out", at - layer["startMs"], layer["endMs"] - layer["startMs"])


def mirror_bars(
    band: list[Band | None], raw: list[Band | None], height: int, cfg: dict[str, Any]
) -> list[Band | None]:
    """Where the picture closes to (or opens from) a sliver in its middle, both bars move
    alike. Dark footage can hide the lower one, so it is taken from the upper one."""
    if all(b is None for b in band):
        return band
    top, bottom = footage_box(band)
    out = list(band)
    slivers = [
        f
        for f, b in enumerate(raw)
        if b is not None
        and b[1] - b[0] <= cfg["sliver"] * (bottom - top)
        and abs(b[0] + b[1] - top - bottom) <= 2 * cfg["sliver_off_centre"] * height
    ]
    slack = cfg["sliver_off_centre"] * height
    for sliver in slivers:
        run = {}
        for step in (-1, 1):
            f, edge = sliver, raw[sliver][0]  # type: ignore[index]
            while 0 <= f < len(raw) and (b := raw[f]) is not None:
                if not top + slack < b[0] <= edge + slack:
                    break
                run[f], edge = b[0], b[0]
                f += step
        # bars travel; a dark shot that happens to read as a sliver does not
        if len(set(run.values())) >= cfg["sliver_min_steps"]:
            for f, upper in run.items():
                out[f] = (upper, bottom - (upper - top))
    return out
