"""Recover a cold open where independent videos fill a blank canvas in a 3 by 3 grid."""

from __future__ import annotations

from itertools import pairwise
from typing import Any

import torch

from .build import ms

PROXY_SIDE = 36


def reveal_runs(luma: torch.Tensor, fps: int) -> list[tuple[int, tuple[int, ...]]]:
    """Find stable video-sized changes, ignoring sparse text on the black canvas."""
    configs = luma[: 6 * fps].reshape(-1, PROXY_SIDE, PROXY_SIDE)
    cells = configs.reshape(-1, 3, 12, 3, 12).permute(0, 1, 3, 2, 4)
    visible = (cells[..., 1:-1, 1:-1] > 18).float().mean(dim=(-1, -2)) >= 0.45
    states = visible.reshape(-1, 9).tolist()
    # Require at least three frames before a state can start or end a video panel.
    boundaries = [0, *(i for i in range(1, len(states)) if states[i] != states[i - 1]), len(states)]
    return [
        (a, tuple(i for i, active in enumerate(states[a]) if active))
        for a, b in pairwise(boundaries)
        if b - a >= 3
    ]


def apply_panel_intro(
    template: dict[str, Any], luma: torch.Tensor, cuts: list[int], fps: int
) -> bool:
    """Replace only the measured prefix; require nine single-tile steps and a row build."""
    runs = reveal_runs(luma, fps)
    if len(runs) < 13 or runs[0][1] or runs[9][1] != tuple(range(9)):
        return False
    if any(
        len(new) != len(old) + 1 or not set(old) < set(new)
        for (_, old), (_, new) in pairwise(runs[:10])
    ):
        return False
    rows = runs[10:13]
    if any(active != tuple(range(3 * i)) for i, (_, active) in enumerate(rows, 1)):
        return False
    end = next((ms(c, fps) for c in cuts if rows[-1][0] < c <= rows[-1][0] + fps // 2), None)
    if end is None:
        return False
    layers = template["layers"]
    if not any(
        layer["type"] == "video_region" and layer["startMs"] == end and layer.get("zIndex", 0) == 0
        for layer in layers
    ):
        return False

    def panel(start: int, stop: int, col: int, row: int, cols: int, label: str) -> dict[str, Any]:
        t = ms(start, fps)
        return {
            "id": label, "type": "video_region", "startMs": t, "endMs": stop,
            "geometry": {"fit": "cover", "keyframes": [{
                "tMs": 0, "x": col / cols, "y": row / 3, "w": 1 / cols, "h": 1 / 3,
            }]},
            "slot": {"slotId": label, "source": None, "signature": {
                "role": "transition" if cols == 1 else "opener", "minContinuousMs": stop - t,
            }},
        }  # fmt: skip

    tiles = []
    for (_, old), (start, new) in pairwise(runs[:10]):
        (cell,) = set(new) - set(old)
        row, col = divmod(cell, 3)
        tiles.append(panel(start, ms(rows[0][0], fps), col, row, 3, f"intro_tile_{cell + 1}"))
    bars = [
        panel(start, end, 0, row, 1, f"intro_row_{row + 1}") for row, (start, _) in enumerate(rows)
    ]
    removed = {
        layer["id"] for layer in layers
        if layer["startMs"] < end and layer["type"] == "video_region"
    }  # fmt: skip
    template["layers"] = [*tiles, *bars, *(layer for layer in layers if layer["id"] not in removed)]
    template["warnings"] = [
        warning for warning in template["warnings"] if warning.get("layerId") not in removed
    ]
    return True
