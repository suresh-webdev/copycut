"""Interpolate source crop offsets in layer time and keep them aligned when a clip is trimmed."""

from __future__ import annotations

from bisect import bisect_right
from typing import Any

Doc = dict[str, Any]


def offset_at(keys: list[Doc], time: float) -> tuple[float, float]:
    i = bisect_right(keys, time, key=lambda k: k["tMs"])
    a = keys[max(0, i - 1)]
    b = keys[min(i, len(keys) - 1)]
    u = 0.0 if a is b else (time - a["tMs"]) / (b["tMs"] - a["tMs"])
    dx = float(a["dx"] + (b["dx"] - a["dx"]) * u)
    dy = float(a["dy"] + (b["dy"] - a["dy"]) * u)
    return dx, dy


def trim_stabilization(track: Doc, start: int, end: int) -> Doc:
    keys = track["keyframes"]
    dx, dy = offset_at(keys, start)
    tail_x, tail_y = offset_at(keys, end)
    return {"zoom": track["zoom"], "keyframes": [
        {"tMs": 0, "dx": dx, "dy": dy},
        *[{**k, "tMs": k["tMs"] - start} for k in keys if start < k["tMs"] < end],
        {"tMs": end - start, "dx": tail_x, "dy": tail_y},
    ]}  # fmt: skip


def retime_stabilization(source: Doc, start: int, end: int, previous_length: int) -> None:
    track = source.get("stabilize")
    if track is None:
        return
    if start < 0 or end > previous_length:
        source.pop("stabilize")
    elif start or end != previous_length:
        source["stabilize"] = trim_stabilization(track, start, end)
