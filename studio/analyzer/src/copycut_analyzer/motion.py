"""Camera motion of a clip, from frame-to-frame phase correlation (no image library).

The clip's crop is split into 2x2 quadrants. Per step, their mean shift is a pan/tilt, their
spread outward a zoom, their turn a roll (reported as `orbit`). A consistent move above the
configured rate is reported as that move; otherwise enough frame-to-frame shake is handheld,
and anything less is static. A dolly cannot be told from a zoom here (no depth): it is
reported as a zoom.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import torch


def phase_shifts(frames: torch.Tensor) -> list[tuple[float, float]]:
    """(dx, dy) in pixels by which the content moved from each frame of a (n, h, w) stack to
    the next (phase correlation with a sub-pixel parabola fit), n - 1 entries."""
    _, h, w = frames.shape
    win = torch.outer(torch.hann_window(h, periodic=False), torch.hann_window(w, periodic=False))
    spectra = torch.fft.fft2((frames - frames.mean(dim=(1, 2), keepdim=True)) * win)
    cross = spectra[:-1].conj() * spectra[1:]
    surface = torch.fft.ifft2(cross / cross.abs().clamp_min(1e-9)).real

    def refine(m1: float, m0: float, p1: float) -> float:
        den = m1 - 2 * m0 + p1
        return 0.0 if den >= 0 else 0.5 * (m1 - p1) / den

    out = []
    for r in surface:
        iy, ix = divmod(int(r.argmax()), w)
        dy = iy + refine(float(r[iy - 1, ix]), float(r[iy, ix]), float(r[(iy + 1) % h, ix]))
        dx = ix + refine(float(r[iy, ix - 1]), float(r[iy, ix]), float(r[iy, (ix + 1) % w]))
        out.append(((dx - w if dx > w / 2 else dx), (dy - h if dy > h / 2 else dy)))
    return out


def camera_motion(
    clip: torch.Tensor, fps: int, frame_width: int, cfg: dict[str, Any]
) -> dict[str, Any] | None:
    """Motion of a (frames, h, w) greyscale clip crop, or None when it cannot be measured.

    Rates are in frame widths per second, measured at the quadrant centres, so a pan, a zoom
    and a roll are compared on the same scale.
    """
    n, h, w = clip.shape
    if n < 2 or min(h, w) < 2 * cfg["min_quadrant_px"]:
        return None
    clip = clip.float()
    hy, hx = h // 2, w // 2
    centres = [(-hx / 2, -hy / 2), (hx / 2, -hy / 2), (-hx / 2, hy / 2), (hx / 2, hy / 2)]
    quads = [(0, hy, 0, hx), (0, hy, hx, 2 * hx), (hy, 2 * hy, 0, hx), (hy, 2 * hy, hx, 2 * hx)]
    radius2 = sum(cx * cx + cy * cy for cx, cy in centres)
    radius = math.sqrt(radius2 / 4)
    moves: list[tuple[float, float, float, float]] = []  # tx, ty, zoom, roll per step
    per_quad = [phase_shifts(clip[:, y0:y1, x0:x1]) for y0, y1, x0, x1 in quads]
    for i in range(n - 1):
        d = [q[i] for q in per_quad]
        tx = sum(v[0] for v in d) / 4
        ty = sum(v[1] for v in d) / 4
        zoom = sum(v[0] * c[0] + v[1] * c[1] for v, c in zip(d, centres, strict=True)) / radius2
        roll = sum(c[0] * v[1] - c[1] * v[0] for v, c in zip(d, centres, strict=True)) / radius2
        moves.append((tx, ty, zoom, roll))
    steps = len(moves)
    per_s = fps / frame_width

    def mean(i: int) -> float:
        return sum(m[i] for m in moves) / steps

    tx, ty, zoom, roll = mean(0), mean(1), mean(2), mean(3)
    path = sum(math.hypot(m[0], m[1]) for m in moves) / steps
    coherent = {
        "pan_tilt": math.hypot(tx, ty) / path if path > 0 else 0.0,
        "zoom": abs(zoom) / max(1e-9, sum(abs(m[2]) for m in moves) / steps),
        "orbit": abs(roll) / max(1e-9, sum(abs(m[3]) for m in moves) / steps),
    }
    rates = {
        "pan_tilt": math.hypot(tx, ty) * per_s,
        "zoom": abs(zoom) * radius * per_s,
        "orbit": abs(roll) * radius * per_s,
    }
    jitter = sum(math.hypot(m[0] - tx, m[1] - ty) for m in moves) / steps * per_s

    def speed(rate: float) -> str:
        return (
            "slow" if rate < cfg["medium_rate"] else "medium" if rate < cfg["fast_rate"] else "fast"
        )

    kind = max(rates, key=lambda k: rates[k])
    if rates[kind] >= cfg["move_rate"] and coherent[kind] >= cfg["coherence_min"]:
        if kind == "zoom":
            return {"type": "zoom", "dir": "in" if zoom > 0 else "out", "speed": speed(rates[kind])}
        if kind == "orbit":
            # content turning clockwise on screen (y down) means the camera rolled anticlockwise
            return {
                "type": "orbit",
                "dir": "ccw" if roll > 0 else "cw",
                "speed": speed(rates[kind]),
            }
        if abs(tx) >= abs(ty):  # content moving left means the camera pans right
            return {
                "type": "pan",
                "dir": "right" if tx < 0 else "left",
                "speed": speed(rates[kind]),
            }
        return {"type": "tilt", "dir": "down" if ty < 0 else "up", "speed": speed(rates[kind])}
    if jitter >= cfg["handheld_rate"]:
        return {"type": "handheld", "speed": speed(jitter)}
    return {"type": "static", "speed": "slow"}


def moves_with_footage(
    frames: torch.Tensor, hole: tuple[int, int, int, int], min_around: float, alike: float
) -> bool:
    """Pure: does the text box `hole` (x, y, w, h) inside a (n, h, w) grey stack move with
    the picture around it? Phase shifts of the box against those of its surround (box
    flattened): a title holds still over a moving picture, a sign in the footage moves along
    (v2's rules board: 14.9 px a step inside, 14.9 around; test3's "Welcome to": 1.4 vs 4.7).
    An animated title moves more than its surround (v14's "NEW YORK CITY": 79.6 vs 37.9), so a
    sign moves within `alike` of it either way. Undecided, and so False, while the surround
    moves under `min_around` pixels a step."""
    x, y, w, h = hole
    if len(frames) < 3:
        return False
    inner = frames[:, y : y + h, x : x + w]
    outer = frames.clone()
    outer[:, y : y + h, x : x + w] = outer.mean()

    def step(stack: torch.Tensor) -> float:
        return sum(abs(dx) + abs(dy) for dx, dy in phase_shifts(stack)) / (len(stack) - 1)

    around = step(outer)
    return around >= min_around and alike * around <= step(inner) <= around / alike


def text_in_footage(
    src: Path, box: tuple[int, int, int, int], start: int, end: int, fps: int,
    size: tuple[int, int], cfg: dict[str, Any],
) -> bool:  # fmt: skip
    """A sign or screen in the footage: its box moves with the picture around it (a box
    height of margin), measured on every other frame of up to `scene_frames`."""
    from .overlay_text import _crop_frames  # here: overlay_text -> signatures -> motion

    x0, y0, x1, y1 = box
    m = y1 - y0
    X0, Y0, X1, Y1 = max(0, x0 - m), max(0, y0 - m), min(size[0], x1 + m), min(size[1], y1 + m)
    rgb = _crop_frames(
        src, (X0, Y0, X1 - X0, Y1 - Y0), start, min(end, start + cfg["scene_frames"]), fps
    )
    grey = rgb.float().mean(-1)[::2]
    hole = (x0 - X0, y0 - Y0, x1 - x0, y1 - y0)
    return moves_with_footage(grey, hole, cfg["scene_around"], cfg["scene_alike"])
