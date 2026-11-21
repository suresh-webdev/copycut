"""Select steady camera paths and fit their corrections inside the source frame."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray

from copycut_schema.upscale import MAX_UPSCALE

from .config import MatchConfig
from .features import FrameFeat, smooth_path


@dataclass(frozen=True, slots=True)
class CameraWindow:
    times: NDArray[np.float64]
    path: NDArray[np.float64]
    shake: float
    aspect: float  # source width / height

    @property
    def span(self) -> float:
        return float(np.max(np.ptp(self.path, axis=0) / [1, self.aspect]))

    def pan(self, motion: dict[str, Any], cfg: MatchConfig) -> bool:
        # Image content moves in the direction opposite to the camera.
        dx, dy = (self.path[0] - self.path[-1]) * [1, 1 / self.aspect]
        travel = float(np.hypot(dx, dy))
        distance = float(
            np.linalg.norm(np.diff(self.path, axis=0) * [1, 1 / self.aspect], axis=1).sum()
        )
        direction = {"left": -dx, "right": dx, "up": -dy, "down": dy}.get(motion.get("dir", ""))
        return (
            travel * 100_000 >= cfg.pan_min_speed * (self.times[-1] - self.times[0])
            and travel >= distance * cfg.pan_coherence
            and (direction is None or direction >= travel * cfg.pan_direction_share)
        )


class CameraTrack:
    def __init__(self, frames: list[FrameFeat], aspect: float) -> None:
        self.times = np.array([f.t_ms for f in frames], dtype=np.float64)
        self.path = np.array([(f.cam_dx, f.cam_dy) for f in frames]).reshape(-1, 2).cumsum(axis=0)
        self.shake = np.array([f.shake if f.shake is not None else np.nan for f in frames])
        self.aspect = aspect

    @property
    def available(self) -> bool:
        return len(self.times) >= 2 and np.isfinite(self.shake).all().item()

    def window(self, start: int, end: int) -> CameraWindow:
        lo, hi = np.searchsorted(self.times, [start, end], side="right")
        middle = self.times[lo:hi]
        times = np.concatenate(([start], middle[middle < end], [end]))
        path = np.stack([np.interp(times, self.times, axis) for axis in self.path.T], axis=1)
        shake = float(np.sqrt(np.mean(np.interp(times, self.times, self.shake) ** 2)))
        return CameraWindow(times - start, path - path[0], shake, self.aspect)


@dataclass(frozen=True, slots=True)
class Stabilization:
    zoom: float
    times: NDArray[np.float64]
    offsets: NDArray[np.float64]

    def to_json(self) -> dict[str, Any]:
        return {"zoom": self.zoom, "keyframes": [
            {"tMs": round(t), "dx": float(dx), "dy": float(dy)}
            for t, (dx, dy) in zip(self.times, self.offsets, strict=True)
        ]}  # fmt: skip


def stabilize(
    camera: CameraWindow,
    kind: str,
    crop: dict[str, float] | None,
    geometry: dict[str, Any],
    canvas: tuple[int, int],
    source: tuple[int, int],
    cfg: MatchConfig,
) -> Stabilization | None:
    """Move the crop along the measured path while keeping its visible area in the media."""
    if geometry.get("fit", "cover") != "cover":
        return None
    path = camera.path
    target = (
        np.median(path, axis=0)
        if kind == "static"
        else smooth_path(path, round(cfg.fps * cfg.pan_smooth_ms / 2000))
    )
    if kind != "static":
        scaled = target * [1, 1 / camera.aspect]
        high = scaled - smooth_path(scaled, round(cfg.fps * cfg.camera_smooth_ms / 2000))
        if float(np.sqrt(np.mean(np.sum(high**2, axis=1)))) * cfg.fps * 100 > cfg.shake_max:
            return None
    offsets = path - target
    base = crop or {"x": 0.0, "y": 0.0, "w": 1.0, "h": 1.0}
    sw, sh = source
    widths = np.array([k["w"] * canvas[0] for k in geometry["keyframes"]])
    heights = np.array([k["h"] * canvas[1] for k in geometry["keyframes"]])
    if abs(geometry.get("sourceTurn") or 0) == 90:
        widths, heights = heights, widths
    widths, heights = widths / sw, heights / sh
    scales = np.maximum(widths / base["w"], heights / base["h"])
    # Cover extents can peak inside a geometry segment where it changes the limiting axis.
    ratios = widths / heights
    cover_w = min(base["w"], float(ratios.max()) * base["h"])
    cover_h = min(base["h"], base["w"] / float(ratios.min()))
    extent = np.array([cover_w, cover_h])
    room = 1 - np.ptp(offsets, axis=0)
    if np.any(room <= 0):
        return None
    zoom = max(1.0, float(np.max(extent / room)))
    if zoom > MAX_UPSCALE or zoom * scales.max() > MAX_UPSCALE:
        return None
    half = extent / (2 * zoom)
    center = np.array([base["x"] + base["w"] / 2, base["y"] + base["h"] / 2])
    best = np.clip(center, half - offsets.min(axis=0), 1 - half - offsets.max(axis=0))
    offsets += best - center
    return Stabilization(zoom, camera.times, offsets)
