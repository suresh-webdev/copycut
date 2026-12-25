"""Recover independently playing equal-height strips revealed from a black frame."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import groupby, pairwise
from typing import Any

import torch

from .build import ms
from .clip_sampling import Box, coverage_boxes, frame_number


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


def _joined_seam(grey: torch.Tensor, frame: int, x: float, samples: int, ratio: float) -> bool:
    """A seam between two shots should disappear when the incoming strip joins its neighbour."""
    _, height, width = grey.shape
    edge = round(x * width)
    if frame < samples or frame + samples > len(grey) or not 3 <= edge <= width - 3:
        return False
    strip = grey[
        frame - samples : frame + samples, height // 10 : height - height // 10, edge - 3 : edge + 3
    ]
    strength = strip.float().diff(dim=2).abs().mean(dim=1).amax(dim=1)
    return bool(strength[:samples].median() >= ratio * strength[samples:].median().clamp(min=1))


def _union_mask(
    columns: list[dict[str, Any]], start: int, end: int, fps: int, tolerance: float,
) -> list[dict[str, Any]]:  # fmt: skip
    """Sample the old coverage on the render grid, rejecting unions with a hole or stepped edge."""
    keys: list[dict[str, Any]] = []
    previous: Box | None = None
    for frame in range(start, end):
        boxes = sorted(
            coverage_boxes(layer, frame, fps)[1]
            for layer in columns if frame >= frame_number(layer["startMs"], fps)
        )  # fmt: skip
        left, top, _, height = boxes[0]
        if any(
            w <= 0 or h <= 0 or abs(y - top) > tolerance or abs(h - height) > tolerance
            for _, y, w, h in boxes
        ):
            return []
        if any(abs(x + w - next_box[0]) > tolerance for (x, _, w, _), next_box in pairwise(boxes)):
            return []
        right = min(1.0, boxes[-1][0] + boxes[-1][2])
        box = (left, top, round(right - left, 4), height)
        if box != previous:
            keys.append({"tMs": ms(frame, fps) - ms(start, fps),
                         **dict(zip("xywh", box, strict=True)), "ease": "hold"})  # fmt: skip
            previous = box
    return keys


def merge_joining_columns(
    template: dict[str, Any], grey: torch.Tensor, fps: int, cfg: dict[str, Any],
) -> None:  # fmt: skip
    """Combine a full-width sweep only when the old strip boundaries vanish as the shot joins."""
    layers = template["layers"]
    groups: dict[int, list[dict[str, Any]]] = {}
    bases = []
    for layer in layers:
        if layer["type"] != "video_region" or layer.get("cutout") or layer.get("matte"):
            continue
        if not layer.get("zIndex"):
            bases.append(layer)
        elif (
            layer["zIndex"] == 1
            and layer.get("slot", {}).get("source") is None
            and len(layer["geometry"]["keyframes"]) == 1
            and not any(
                layer.get(key)
                for key in (
                    "clip",
                    "tracks",
                    "presets",
                    "effects",
                    "timeMap",
                    "transitionIn",
                    "transitionOut",
                )
            )
        ):
            groups.setdefault(layer["endMs"], []).append(layer)

    tolerance, samples = cfg["column_join_tolerance"], cfg["column_join_frames"]
    for end_ms, columns in groups.items():
        if len(columns) < cfg["column_join_min"]:
            continue
        columns.sort(key=lambda layer: layer["geometry"]["keyframes"][0]["x"])
        rects = [layer["geometry"]["keyframes"][0] for layer in columns]
        seams = [rect["x"] for rect in rects[1:]]
        starts = [frame_number(layer["startMs"], fps) for layer in columns]
        if starts[0] > starts[-1]:
            columns.reverse()
            starts.reverse()
            seams.reverse()
        end = frame_number(end_ms, fps)
        if (
            rects[0]["x"] > tolerance
            or rects[-1]["x"] + rects[-1]["w"] < 1 - tolerance
            or any(abs(a["x"] + a["w"] - b["x"]) > tolerance for a, b in pairwise(rects))
            or any(b - a < samples for a, b in pairwise(starts))
            or end > len(grey)
            or not any(
                base["startMs"] < columns[0]["startMs"] and base["endMs"] == columns[-1]["startMs"]
                for base in bases
            )
            or not all(
                _joined_seam(grey, at, x, samples, cfg["column_join_ratio"])
                for at, x in zip(starts[1:], seams, strict=True)
            )
        ):
            continue
        mask = _union_mask(columns, starts[0], end, fps, tolerance)
        if not mask:
            continue
        first = columns[0]
        first["geometry"]["keyframes"] = [
            {"tMs": 0, "x": 0.0, "y": 0.0, "w": 1.0, "h": 1.0, "ease": "hold"}
        ]
        first["mask"] = {"keyframes": mask}
        discarded = {layer["id"] for layer in columns[1:]}
        layers[:] = [layer for layer in layers if layer["id"] not in discarded]
        template["warnings"] = [
            warning for warning in template["warnings"] if warning.get("layerId") not in discarded
        ]
