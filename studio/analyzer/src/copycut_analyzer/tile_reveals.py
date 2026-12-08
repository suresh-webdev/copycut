"""Tile transitions: grid lines show for a moment while the next shot arrives tile by tile.

`grid.py` handles grids that stay on screen for the whole Reel; here the lines are only
there during the transition, so they are looked for frame by frame.
"""

from __future__ import annotations

import copy
import subprocess
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any, cast

import torch

from copycut_schema.preset_ops import move_layer_edges

from .build import ms

TIMEOUT_S = 600
THUMB = 120  # side of the small grey frame tile contents are compared on (divides by 3, 4, 5, 6)
SIZES = (3, 4, 5, 6)


@dataclass(frozen=True)
class TileReveal:
    start: int
    end: int  # first frame without the lines
    cells: int  # the grid is cells x cells
    order: list[int]
    steps: tuple[tuple[int, int], ...]  # frame, how many tiles show the next shot from it


def line_share(grey: torch.Tensor, cells: int, contrast: float) -> float:
    """How much of the grid's inner lines is drawn on one frame: for each, the share of its
    length that stands out from the pixels two away; one hidden line is forgiven."""
    shares = []
    for plane in (grey, grey.T):
        width = plane.shape[1]
        for k in range(1, cells):
            x = round(width * k / cells)
            band = plane[:, x - 4 : x + 5].float()
            at, left, right = band[:, 2:7], band[:, 0:5], band[:, 4:9]
            thin = ((at - left).sign() * (at - right).sign() > 0) & (
                torch.minimum((at - left).abs(), (at - right).abs()) > contrast
            )
            shares.append(float(thin.float().mean(0).max()))
    return sorted(shares)[1]


def windows(shares: list[float], fps: int, cfg: dict[str, Any]) -> list[tuple[int, int]]:
    """Runs of frames with the lines drawn: long enough to see, too short to be a layout."""
    out, start = [], None
    for i, v in enumerate([*shares, 0.0]):
        on = v >= cfg["brief_line_share"]
        if on and start is None:
            start = i
        elif not on and start is not None:
            if cfg["brief_min_frames"] <= i - start <= cfg["brief_max_seconds"] * fps:
                out.append((start, i))
            start = None
    return out


def _alike(a: torch.Tensor, b: torch.Tensor) -> float:
    a, b = a.float().flatten(), b.float().flatten()
    a, b = a - a.mean(), b - b.mean()
    # unsigned: an inverted flash over the transition shows the same picture
    return abs(float((a * b).sum() / (a.norm() * b.norm()).clamp(min=1e-6)))


def arrivals(
    thumbs: torch.Tensor, start: int, end: int, cells: int
) -> tuple[list[int], tuple[tuple[int, int], ...]]:
    """(tile order, (frame, tiles shown) steps). A tile has arrived from the first frame it
    looks more like the picture after the lines than the one before and stays so."""
    side = THUMB // cells
    before, after = thumbs[start - 1].float(), thumbs[end].float()
    arrived = []
    for tile in range(cells * cells):
        row, col = divmod(tile, cells)
        box = (slice(row * side + 1, (row + 1) * side - 1),
               slice(col * side + 1, (col + 1) * side - 1))  # fmt: skip
        frame = end - 1
        while frame > start and _alike(thumbs[frame - 1][box], after[box]) > _alike(
            thumbs[frame - 1][box], before[box]
        ):
            frame -= 1
        arrived.append(frame)
    order = sorted(range(cells * cells), key=lambda t: (arrived[t], t))
    steps = tuple((f, sum(a <= f for a in arrived)) for f in sorted(set(arrived)))
    return order, steps


def _grey_frames(src: Path, width: int, height: int) -> Iterator[torch.Tensor]:
    command = ["ffmpeg", "-nostdin", "-v", "error", "-i", str(src),
               "-f", "rawvideo", "-pix_fmt", "gray", "-"]  # fmt: skip
    with subprocess.Popen(command, stdout=subprocess.PIPE) as decode:
        watchdog = threading.Timer(TIMEOUT_S, decode.kill)
        watchdog.start()
        try:
            pipe = cast(IO[bytes], decode.stdout)
            while len(raw := pipe.read(width * height)) == width * height:
                yield torch.frombuffer(bytearray(raw), dtype=torch.uint8).view(height, width)
        finally:
            watchdog.cancel()


def find(
    src: Path, width: int, height: int, fps: int, frames: int, cfg: dict[str, Any]
) -> list[TileReveal]:
    shares: dict[int, list[float]] = {n: [] for n in SIZES}
    thumbs = []
    for i, grey in enumerate(_grey_frames(src, width, height)):
        if i >= frames:
            continue
        for n in SIZES:
            shares[n].append(line_share(grey, n, cfg["line_contrast"]))
        small = torch.nn.functional.interpolate(
            grey[None, None].float(), size=(THUMB, THUMB), mode="area"
        )
        thumbs.append(small[0, 0].to(torch.uint8))
    out = []
    for n in SIZES:
        for start, end in windows(shares[n], fps, cfg):
            if start == 0 or end >= len(thumbs):
                continue
            order, steps = arrivals(torch.stack(thumbs[: end + 1]), start, end, n)
            out.append(TileReveal(start, end, n, order, steps))
    return sorted(out, key=lambda r: r.start)


def add(
    template: dict[str, Any], src: Path, size: tuple[int, int], fps: int, frames: int,
    cfg: dict[str, Any],
) -> None:  # fmt: skip
    apply(template, find(src, *size, fps, frames, cfg), fps)


def apply(template: dict[str, Any], found: list[TileReveal], fps: int) -> None:
    """Each transition becomes: the outgoing clip running to its end, the next clip over it
    from its start, opened tile by tile, and the grid lines for as long as they show."""
    layers = template["layers"]
    for number, reveal in enumerate(found, start=1):
        start, end = ms(reveal.start, fps), ms(reveal.end, fps)
        base = [la for la in layers if la["type"] == "video_region" and not la.get("zIndex")]
        old = next((la for la in base if la["startMs"] < start <= la["endMs"]), None)
        new = next((la for la in base if la["startMs"] < end < la["endMs"]), None)
        if old is None or new is None:
            continue
        if "mask" in old or "mask" in new:  # splitting would leave mask keyframes outside
            template["warnings"].append(
                {
                    "code": "UNSUPPORTED_EFFECT",
                    "layerId": new["id"],
                    "message": "A tile transition over a moving mask is rendered as a hard cut.",
                }
            )
            continue
        # clips and pops the cut detector made out of single tiles
        inside = [
            la for la in layers
            if la["type"] == "video_region" and la is not old and la is not new
            and start <= la["startMs"] < end and la["endMs"] <= end
        ]  # fmt: skip
        if new is old:
            new = copy.deepcopy(old)
            new["id"] = f"{old['id']}_tiles"
            new["slot"]["slotId"] = slot = f"{old['slot']['slotId']}_tiles"
            new["slot"]["signature"]["refFrames"] = [
                f"emb:ref/{slot}_{part}" for part in ("start", "mid", "end")
            ]
            layers.insert(layers.index(old) + 1, new)
        new_end = new["endMs"]
        move_layer_edges(old, old["startMs"], end)
        move_layer_edges(new, start, new_end)
        new.pop("startBeat", None)
        new["clip"] = {"shape": "tiles", "cols": reveal.cells, "rows": reveal.cells,
                       "order": reveal.order}  # fmt: skip
        size = reveal.cells * reveal.cells
        new["tracks"] = {
            "clipProgress": [
                *(
                    {"tMs": ms(f, fps) - start, "v": (count - 0.5) / size, "ease": "hold"}
                    for f, count in reveal.steps
                ),
                {"tMs": end - start, "v": 1, "ease": "hold"},
            ]
        }
        for layer in (old, new):
            layer["slot"]["signature"]["minContinuousMs"] = layer["endMs"] - layer["startMs"]
        for gone in inside:
            layers.remove(gone)
        layers.append(
            {
                "id": f"tile_lines_{number}",
                "type": "shape",
                "startMs": start,
                "endMs": end,
                "zIndex": 5,  # over the footage, under the text
                "fill": {
                    "kind": "grid",
                    "color": "#000000",
                    "cols": reveal.cells,
                    "rows": reveal.cells,
                    "width": 0.0015,
                },
            }
        )
        template["warnings"].append(
            {
                "code": "UNSUPPORTED_EFFECT",
                "layerId": new["id"],
                "message": "Tiles flash pale before they clear; only the tile order and grid "
                "lines are reproduced.",
            }
        )
