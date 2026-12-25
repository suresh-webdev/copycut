"""Tile transitions: successive cells switch to the next shot.

`grid.py` handles grids that stay on screen for the whole Reel; here the lines are only
there during the transition, so they are looked for frame by frame. Transitions without drawn
lines are fitted from the change of picture in each cell and the seams at their boundaries.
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
    end: int  # first frame after the reveal
    rows: int
    cols: int
    order: list[int]
    steps: tuple[tuple[int, int], ...]  # frame, how many tiles show the next shot from it
    has_lines: bool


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


def _tile_seams(
    frames: torch.Tensor, jumps: torch.Tensor, good: torch.Tensor, rows: int, cols: int,
) -> float:  # fmt: skip
    """Look for an edge on each axis while neighbouring cells show different shots."""
    h, w = THUMB // rows, THUMB // cols
    scores: tuple[list[float], list[float]] = ([], [])
    for cell in good.nonzero().flatten().tolist():
        row, col = divmod(cell, cols)
        for axis, neighbour, exists in (
            (0, cell + 1, col + 1 < cols),
            (1, cell + cols, row + 1 < rows),
        ):
            if not exists or not good[neighbour] or jumps[cell] == jumps[neighbour]:
                continue
            start, end = sorted((int(jumps[cell]), int(jumps[neighbour])))
            band = frames[start:end]
            if axis == 0:
                edge = (col + 1) * w
                strip = band[:, row * h + 3 : (row + 1) * h - 3, edge - 5 : edge + 5]
            else:
                edge = (row + 1) * h
                strip = band[:, edge - 5 : edge + 5, col * w + 3 : (col + 1) * w - 3]
                strip = strip.transpose(1, 2)
            gradient = strip.float().diff(dim=2).abs().mean(dim=1)
            centre = gradient[:, 3:6].amax(dim=1)
            background = gradient[:, [0, 1, 7, 8]].mean(dim=1)
            scores[axis].append(float(((centre + 2) / (background + 2)).quantile(0.5)))
    return min(sorted(s, reverse=True)[1] if len(s) > 1 else 0.0 for s in scores)


def _tile_switches(
    thumbs: torch.Tensor, rows: int, cols: int, reach: int, cfg: dict[str, Any],
) -> list[tuple[float, float, TileReveal]]:  # fmt: skip
    """Fit each cell to the scene before or after a window, with one switch per cell."""
    count = len(thumbs)
    h, w = THUMB // rows, THUMB // cols
    cells = thumbs.view(count, rows, h, cols, w).permute(0, 1, 3, 2, 4)
    ink = cells[:, :, :, 3:-3, 3:-3].reshape(count, rows * cols, -1).float()
    ink -= ink.mean(dim=-1, keepdim=True)
    ink /= ink.norm(dim=-1, keepdim=True).clamp(min=20)
    similarities = torch.zeros((count, reach + 1, rows * cols))
    for lag in range(reach + 1):
        similarities[: count - lag, lag] = (ink[: count - lag] * ink[lag:]).sum(dim=-1)

    found = []
    min_steps, slack = cfg["brief_min_frames"], cfg["unlined_edge_slack"]
    for duration in range(min_steps + slack, reach + 1):
        starts = torch.arange(count - duration)[:, None]
        step = torch.arange(duration + 1)
        before = similarities[starts, step]
        after = similarities[starts + step, duration - step]
        preference = after - before
        jumps = preference.cumsum(dim=1)[:, :-1].argmin(dim=1, keepdim=True) + 1
        prev = preference.gather(1, jumps - 1)
        next_ = preference.gather(1, jumps)
        holds = torch.minimum(before.gather(1, jumps - 1), after.gather(1, jumps))
        err = torch.where(step[None, :, None] < jumps, preference, -preference)
        fit = err.clamp(min=0).mean(dim=1)
        margin = cfg["unlined_margin"]
        good = (
            (fit < cfg["unlined_residual"])
            & (prev[:, 0] < -margin)
            & (next_[:, 0] > margin)
            & (holds[:, 0] > cfg["unlined_like"])
        )
        enough_cells = good.sum(dim=1) >= rows * cols - cfg["unlined_missing"]
        for a in enough_cells.nonzero().flatten().tolist():
            at = jumps[a, 0]
            observed: list[int] = at[good[a]].tolist()
            evidence = sorted(set(observed))
            if len(evidence) < min_steps or evidence[0] > slack or evidence[-1] < duration - slack:
                continue
            seam = _tile_seams(thumbs[a : a + duration + 1], at, good[a], rows, cols)
            strength = (next_[a, 0] - prev[a, 0] - 2 * fit[a])[good[a]].mean()
            if seam < cfg["unlined_seam"] or strength < cfg["unlined_fit"]:
                continue
            start = a + evidence[0]
            last = a + evidence[-1]
            switches = (at + a).clamp(start, last)
            order = switches.argsort(stable=True).tolist()
            switch_frames: list[int] = switches.tolist()
            steps = tuple(
                (frame, sum(at <= frame for at in switch_frames))
                for frame in sorted(set(switch_frames))
            )
            coverage = len(observed) / (rows * cols)
            found.append(
                (coverage, seam, TileReveal(start, last + 1, rows, cols, order, steps, False))
            )
    return found


def unlined(thumbs: torch.Tensor, fps: int, cfg: dict[str, Any]) -> list[TileReveal]:
    reach = min(round(cfg["unlined_seconds"] * fps), len(thumbs) - 1)
    if reach < cfg["brief_min_frames"] + cfg["unlined_edge_slack"]:
        return []
    candidates = [
        fit
        for rows, cols in ((3, 3), (3, 4), (4, 3), (4, 4))
        for fit in _tile_switches(thumbs, rows, cols, reach, cfg)
    ]
    winners: list[TileReveal] = []
    for _, _, reveal in sorted(candidates, key=lambda fit: fit[:2], reverse=True):
        if reveal.start >= cfg["brief_min_frames"] and all(
            reveal.end <= old.start or old.end <= reveal.start for old in winners
        ):
            winners.append(reveal)
    return winners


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


def _thumb(grey: torch.Tensor) -> torch.Tensor:
    small = torch.nn.functional.interpolate(
        grey[None, None].float(), size=(THUMB, THUMB), mode="area"
    )
    return small[0, 0].to(torch.uint8)


def add_unlined(
    template: dict[str, Any], grey: torch.Tensor, fps: int, cfg: dict[str, Any],
) -> None:  # fmt: skip
    if len(grey):
        apply(template, unlined(torch.stack([_thumb(frame) for frame in grey]), fps, cfg), fps)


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
        thumbs.append(_thumb(grey))
    if not thumbs:
        return []
    proxy = torch.stack(thumbs)
    out = []
    for n in SIZES:
        for start, end in windows(shares[n], fps, cfg):
            if start == 0 or end >= len(thumbs):
                continue
            order, steps = arrivals(proxy, start, end, n)
            out.append(TileReveal(start, end, n, n, order, steps, True))
    plain = [
        fit for fit in unlined(proxy, fps, cfg)
        if all(fit.end <= other.start or other.end <= fit.start for other in out)
    ]  # fmt: skip
    return sorted([*out, *plain], key=lambda r: r.start)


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
        if not reveal.has_lines and any(
            any(key in layer for key in ("mask", "clip", "tracks", "transitionIn", "transitionOut"))
            or len(layer["geometry"]["keyframes"]) > 1
            for layer in (old, new)
        ):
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
        new["clip"] = {"shape": "tiles", "cols": reveal.cols, "rows": reveal.rows,
                       "order": reveal.order}  # fmt: skip
        size = reveal.rows * reveal.cols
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
        if not reveal.has_lines:
            continue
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
                    "cols": reveal.cols,
                    "rows": reveal.rows,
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
