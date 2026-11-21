"""Independent collage cells in a 3-by-3 grid, detected from sustained seams.

A grid line alone can sit over one continuous picture. Compare pixels several columns to
either side of the line with equally separated samples inside each neighbouring cell.
"""

from __future__ import annotations

from itertools import pairwise
from typing import Any

import torch

from .build import ms


def _seam_strength(image: torch.Tensor) -> list[torch.Tensor]:
    _, height, width = image.shape
    samples = []
    for row in range(3):
        lo, hi = height * row // 3 + 3, height * (row + 1) // 3 - 3
        scan = image[:, lo:hi]
        for col in (1, 2):
            x = col * width // 3
            across = (scan[..., x - 2] - scan[..., x + 2]).abs()
            within_left = (scan[..., x - 6] - scan[..., x - 2]).abs()
            within_right = (scan[..., x + 6] - scan[..., x + 2]).abs()
            samples.append((across - (within_left + within_right) / 2).mean(dim=1))
    return samples


def collage_intervals(
    grey: torch.Tensor, changes: torch.Tensor, fps: int
) -> list[list[tuple[int, int, int]]]:
    """Each qualifying epoch yields (cell index, open frame, close frame) windows."""
    if min(grey.shape[1:]) < 36 or len(grey) < 4:
        return []
    grey = grey.float()
    edges = torch.stack(_seam_strength(grey) + _seam_strength(grey.transpose(1, 2)), dim=1)
    dense = ((edges >= 12).sum(dim=1) >= 7).tolist()
    bounds = [0, *(i for i in range(1, len(dense)) if dense[i] != dense[i - 1]), len(dense)]
    prev = torch.cat((changes[:1], changes[:-1])).clamp_min(2.0)
    switches = (changes >= 20) & (changes >= 2 * prev)
    results: list[list[tuple[int, int, int]]] = []
    for start, end in pairwise(bounds):
        if not dense[start] or end - start < max(4, fps // 3):
            continue
        mid = (start + end) // 2
        reach = round(1.5 * fps)
        windows = []
        for cell in range(9):
            events = switches[:, cell].nonzero().flatten().tolist()
            opening = max((f for f in events if mid - reach <= f <= mid), default=-1)
            closing = next((f for f in events if mid < f <= mid + reach), -1)
            if opening >= 0 and closing > mid:
                windows.append((cell, opening, closing))
        if len(windows) >= 7 and (not results or windows != results[-1]):
            results.append(windows)
    return results


def add_collages(
    template: dict[str, Any], collages: list[list[tuple[int, int, int]]], fps: int
) -> None:
    """Add one separately matchable source per independent visible cell."""
    limit = template["meta"]["durationMs"]
    for no, cells in enumerate(collages):
        for cell, start, end in cells:
            a, b = ms(start, fps), min(limit, ms(end, fps))
            if a >= b:
                continue
            row, col = divmod(cell, 3)
            slot = f"collage_{no + 1}_{cell + 1}"
            template["layers"].append({
                "id": slot, "type": "video_region", "startMs": a, "endMs": b, "zIndex": 4,
                "geometry": {"fit": "cover", "keyframes": [
                    {"tMs": 0, "x": col / 3, "y": row / 3, "w": 1 / 3, "h": 1 / 3}
                ]},
                "slot": {"slotId": slot, "source": None, "signature": {
                    "role": "detail", "minContinuousMs": b - a,
                    "refFrames": [f"emb:ref/{slot}_{key}" for key in ("start", "mid", "end")],
                }},
            })  # fmt: skip


def restore_column_opening(template: dict[str, Any], grey: torch.Tensor, fps: int) -> None:
    """A single picture can arrive one column at a time before the collage begins."""
    if min(grey.shape[1:]) < 36:
        return
    _, h, w = grey.shape
    active = []
    for col in range(3):
        a, b = col * w // 3 + 2, (col + 1) * w // 3 - 2
        pixels = grey[: 2 * fps, h // 8 : h - h // 8, a:b]
        active.append(((pixels > 18).float().mean(dim=(1, 2)) > 0.6).tolist())
    onset = [next((f for f in range(len(run) - 2) if all(run[f : f + 3])), -1) for run in active]
    if onset[0] < 2 or not onset[0] < onset[1] < onset[2]:
        return
    if not all(all(run[start : onset[-1] + 3]) for run, start in zip(active, onset, strict=True)):
        return
    layer = next((la for la in template["layers"] if la["type"] == "video_region"), None)
    if layer is None or not ms(onset[1], fps) <= layer["startMs"] <= ms(onset[2], fps):
        return
    layer["startMs"] = ms(onset[0], fps)
    layer["geometry"] = {
        "fit": "cover",
        "keyframes": [{"tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1}],
    }
    layer.pop("mask", None)
    layer.pop("presets", None)
    layer["clip"] = {"shape": "tiles", "cols": 3, "rows": 3, "order": [0, 3, 6, 1, 4, 7, 2, 5, 8]}
    layer["tracks"] = {
        "clipProgress": [
            {"tMs": ms(f, fps) - layer["startMs"], "v": v, "ease": "hold"}
            for f, v in zip(onset, (2.5 / 9, 5.5 / 9, 1), strict=True)
        ]
    }
    layer["slot"]["signature"]["minContinuousMs"] = layer["endMs"] - layer["startMs"]


def add_cell_flashes(
    template: dict[str, Any],
    grey: torch.Tensor,
    collages: list[list[tuple[int, int, int]]],
    fps: int,
) -> None:
    """Draw single-frame bright tile flashes as overlays instead of video slots."""
    _, height, width = grey.shape
    placed: set[tuple[int, int]] = set()
    for cells in collages:
        for cell, _, frame in cells:
            if not 0 < frame < len(grey) - 1 or (cell, frame) in placed:
                continue
            row, col = divmod(cell, 3)
            patch = grey[
                frame - 1 : frame + 2,
                row * height // 3 : (row + 1) * height // 3,
                col * width // 3 : (col + 1) * width // 3,
            ]
            before, peak, after = patch.float().mean(dim=(1, 2)).tolist()
            if peak < 205 or peak - max(before, after) < 45:
                continue
            layer = {
                "id": f"cell_flash_{frame}_{cell}", "type": "shape", "zIndex": 6,
                "startMs": ms(frame, fps), "endMs": ms(frame + 1, fps),
                "geometry": {"keyframes": [
                    {"tMs": 0, "x": col / 3, "y": row / 3, "w": 1 / 3, "h": 1 / 3}
                ]},
                "fill": {"kind": "solid", "color": "#FFFFFF"},
            }  # fmt: skip
            placed.add((cell, frame))
            template["layers"].append(layer)
