"""Recover independently playing equal-height strips revealed from a black frame."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import groupby, pairwise
from typing import Any

import torch

from .build import ms


@dataclass(frozen=True, slots=True)
class StripRun:
    start: int
    end: int
    rows: int
    changes: tuple[tuple[int, int], ...]


def detect_runs(grey: torch.Tensor, fps: int, cfg: dict[str, Any]) -> list[StripRun]:
    """Require one complete strip at a time and a return to black after the build."""
    _, height, width = grey.shape
    pixels = grey.to(torch.int16)
    runs: list[StripRun] = []
    for count in range(8, 3, -1):
        edges = [round(height * row / count) for row in range(count + 1)]
        margin, side = max(1, height // 100), max(1, width // 24)
        if min(b - a for a, b in pairwise(edges)) <= 2 * margin or width <= 2 * side:
            continue
        rows = [pixels[:, a + margin : b - margin, side:-side] for a, b in pairwise(edges)]
        occupancy = torch.stack(
            [(row > cfg["strip_luma"]).float().mean(dim=(1, 2)) for row in rows], dim=1
        )
        states = (occupancy >= cfg["strip_active_share"]).tolist()
        spans = []
        cursor = 0
        for state, group in groupby(states):
            end = cursor + sum(1 for _ in group)
            spans.append((cursor, end, {i for i, active in enumerate(state) if active}))
            cursor = end
        for i in range(1, len(spans) - count):
            previous, following = spans[i - 1], spans[i + count]
            build = spans[i : i + count]
            start, end = build[0][0], build[-1][1]
            if previous[2] or following[2] or end - start > cfg["strip_max_seconds"] * fps:
                continue
            if any(start < run.end and run.start < end for run in runs):
                continue
            revealed = _build_rows(build, occupancy, cfg)
            if revealed is None:
                continue
            changes = torch.stack(
                [
                    (row.diff(dim=0).abs() > cfg["strip_cut_pixel"]).float().mean(dim=(1, 2))
                    for row in rows
                ],
                dim=1,
            )
            replacements = []
            for frame in range(build[-1][0] + 1, end):
                strength, row = changes[frame - 1].topk(2)
                if (
                    strength[0] >= cfg["strip_cut_share"]
                    and strength[1] <= cfg["strip_outside_share"]
                ):
                    replacements.append((frame, int(row[0])))
            if len({row for _, row in replacements}) < 2:
                continue  # a picture revealed in strips could still be a single source
            runs.append(StripRun(start, end, count, tuple(revealed + replacements)))
    return sorted(runs, key=lambda run: run.start)


def _build_rows(
    spans: list[tuple[int, int, set[int]]], occupancy: torch.Tensor, cfg: dict[str, Any]
) -> list[tuple[int, int]] | None:
    previous: set[int] = set()
    revealed: list[tuple[int, int]] = []
    for start, end, active in spans:
        if end - start < 2 or len(active) != len(previous) + 1 or not previous <= active:
            return None
        (row,) = active - previous
        inactive = [i for i in range(occupancy.shape[1]) if i not in active]
        if occupancy[start, row] < cfg["strip_filled_share"] or any(
            occupancy[start, i] > cfg["strip_dark_share"] for i in inactive
        ):
            return None
        revealed.append((start, row))
        previous = active
    return revealed


def apply_runs(template: dict[str, Any], runs: list[StripRun], fps: int) -> None:
    """Replace only video regions wholly within the measured strip episode."""
    for run in runs:
        start, end = ms(run.start, fps), ms(run.end, fps)
        layers = template["layers"]
        old = [la for la in layers if la["type"] == "video_region"
               and la["startMs"] < end and la["endMs"] > start]  # fmt: skip
        if not old or any(la["startMs"] < start or la["endMs"] > end for la in old):
            continue
        removed = {la["id"] for la in old}
        added = []
        for row in range(run.rows):
            cuts = [f for f, index in run.changes if index == row]
            for a, b in pairwise([*cuts, run.end]):
                layer_id = f"row_reveal_{a}_{row + 1}"
                t = ms(a, fps)
                stop = ms(b, fps)
                added.append({
                    "id": layer_id, "type": "video_region", "startMs": t, "endMs": stop,
                    "geometry": {"fit": "cover", "keyframes": [{
                        "tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1,
                    }]},
                    "mask": {"keyframes": [{
                        "tMs": 0, "x": 0, "y": row / run.rows, "w": 1, "h": 1 / run.rows,
                    }]},
                    "slot": {"slotId": layer_id, "source": None, "signature": {
                        "role": "transition", "minContinuousMs": stop - t,
                    }},
                })  # fmt: skip
        template["layers"] = [la for la in layers if la["id"] not in removed] + added
        template["warnings"] = [w for w in template["warnings"] if w.get("layerId") not in removed]
