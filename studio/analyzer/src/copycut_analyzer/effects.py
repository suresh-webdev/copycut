"""Picture effects on full-frame Reels that the band family never had (v2's beat transition:
the outgoing clip turns negative, a whip blur crosses the cut, the incoming clip starts
negative and turns back).

Detection works on a small luma grid per frame (`profiles.luma_grid`) and a sharpness curve
from the grey proxy, and rewrites the template's base clips (in place, inside `analyze`):

- A frame whose grid is strongly ANTI-correlated with the frame before toggles negative on or
  off. A pair of toggles at most `invert_max_ms` apart is a window shown negative.
- The boundaries the cut detector put inside a window (a negative frame changes as much as a
  cut) collapse to one: the boundary nearest the window's middle is the real cut, or none when
  the same footage turned negative and back.
- The outgoing clip gets a `negative` preset over its part of the window, the incoming one over
  its part (ADR 0003 presets).
- Frames next to the cut much softer than the clips around it are a whip: `zoom_blur_out` on
  the outgoing clip and `zoom_blur_in` on the incoming one, as long as the soft run.
"""

from __future__ import annotations

from typing import Any

import torch
import torch.nn.functional as F

from copycut_schema.preset_ops import move_layer_edges

from .build import ms


def _corr(a: torch.Tensor, b: torch.Tensor) -> float:
    a, b = a - a.mean(), b - b.mean()
    return float((a * b).sum() / (a.norm() * b.norm() + 1e-6))


def invert_windows(grid: torch.Tensor, max_frames: int, toggle: float) -> list[tuple[int, int]]:
    """Pure: [start, end) frame windows shown negative. `grid`: (frames, cells) luma."""
    toggles = [f for f in range(1, len(grid)) if _corr(grid[f], grid[f - 1]) <= -toggle]
    out: list[tuple[int, int]] = []
    i = 0
    while i + 1 < len(toggles):
        a, b = toggles[i], toggles[i + 1]
        if b - a <= max_frames:
            out.append((a, b))
            i += 2
        else:
            i += 1  # a lone toggle: a hard cut to unrelated footage, not a flash
    return out


def sharpness(grey: torch.Tensor) -> list[float]:
    """Mean |gradient| per frame of a grey proxy (frames, h, w)."""
    g = grey.float().unsqueeze(1)
    k = torch.tensor([[[[-1.0, 0, 1]]]])
    gx = F.conv2d(g, k).abs().mean(dim=(1, 2, 3))
    gy = F.conv2d(g, k.transpose(2, 3)).abs().mean(dim=(1, 2, 3))
    return (gx + gy).tolist()


def soft_run(sharp: list[float], cut: int, reach: int, drop: float) -> tuple[int, int]:
    """Pure: frames (before, after) the cut that are softer than `drop` x the sharpness of the
    clips either side (median of the `reach` frames beyond the window)."""
    lo, hi = max(0, cut - 3 * reach), min(len(sharp), cut + 3 * reach)
    ref = sorted(sharp[lo : max(lo + 1, cut - reach)] + sharp[min(hi - 1, cut + reach) : hi])
    if not ref:
        return 0, 0
    limit = drop * ref[len(ref) // 2]
    before = 0
    while cut - before - 1 >= 0 and before < reach and sharp[cut - before - 1] < limit:
        before += 1
    after = 0
    while cut + after < len(sharp) and after < reach and sharp[cut + after] < limit:
        after += 1
    return before, after


def apply_flashes(
    template: dict[str, Any], windows: list[tuple[int, int]], sharp: list[float], fps: int,
    cfg: dict[str, Any],
) -> None:  # fmt: skip
    """Rewrite the base clips around each negative window (see the module docstring)."""
    for a, b in windows:
        base = sorted(
            (la for la in template["layers"]
             if la["type"] == "video_region" and la.get("zIndex", 0) == 0 and "cutout" not in la),
            key=lambda la: la["startMs"],
        )  # fmt: skip
        start_ms, end_ms = ms(a, fps), ms(b, fps)
        # from the clip showing the frame before the window to the one showing the frame after
        # it: the cut detector also cuts where the negative starts and stops
        before_ms, after_ms = ms(a - 1, fps), ms(b + 1, fps)
        touched = [la for la in base if la["startMs"] < after_ms and la["endMs"] > before_ms]
        if not touched:
            continue
        bounds = [la["startMs"] for la in touched[1:] if start_ms <= la["startMs"] <= end_ms]
        inner = [t for t in bounds if start_ms < t < end_ms] or bounds
        middle = (start_ms + end_ms) / 2
        cut_ms = min(inner, key=lambda t: abs(t - middle)) if inner else None
        first, last = touched[0], touched[-1]
        # the incoming clip is the one that runs on after the window
        incoming = last if cut_ms is not None else None
        drop = [la for la in touched if la is not first and la is not incoming]
        if cut_ms is None:
            move_layer_edges(first, first["startMs"], max(la["endMs"] for la in touched))
            _invert(first, start_ms, end_ms)
        else:
            assert incoming is not None  # noqa: S101 - set with cut_ms
            move_layer_edges(first, first["startMs"], cut_ms)
            move_layer_edges(incoming, cut_ms, incoming["endMs"])
            _invert(first, start_ms, cut_ms)
            _invert(incoming, cut_ms, end_ms)
            cut = round(cut_ms * fps / 1000)
            before, after = soft_run(sharp, cut, round(cfg["whip_reach_ms"] * fps / 1000),
                                     cfg["whip_drop"])  # fmt: skip
            if before:
                length = first["endMs"] - first["startMs"]
                _use(first, "zoom_blur_out", length - (cut_ms - ms(cut - before, fps)), length)
            if after:
                _use(incoming, "zoom_blur_in", 0, ms(cut + after, fps) - cut_ms)
        gone = {la["id"] for la in drop}
        template["layers"] = [la for la in template["layers"] if la["id"] not in gone]
        template["warnings"] = [w for w in template["warnings"] if w.get("layerId") not in gone]
    for la in template["layers"]:
        if la["type"] == "video_region":
            for k in [*la["geometry"]["keyframes"], *(la.get("mask") or {}).get("keyframes", [])]:
                k["tMs"] = min(k["tMs"], la["endMs"] - la["startMs"])
            sig = la["slot"]["signature"]
            sig["minContinuousMs"] = min(sig.get("minContinuousMs", 0), la["endMs"] - la["startMs"])


def _invert(layer: dict[str, Any], start_ms: int, end_ms: int) -> None:
    """Add a negative window, clipped to the layer (a clip can turn negative at its start
    and again at its end: one `invert` effect each)."""
    frm = max(0, start_ms - layer["startMs"])
    to = min(layer["endMs"], end_ms) - layer["startMs"]
    if to > frm:
        _use(layer, "negative", frm, to)


def _use(layer: dict[str, Any], name: str, frm: int, to: int) -> None:
    """A registry preset over [frm, to] of the layer (ADR 0003)."""
    layer.setdefault("presets", []).append({"name": name, "fromMs": frm, "toMs": to})
