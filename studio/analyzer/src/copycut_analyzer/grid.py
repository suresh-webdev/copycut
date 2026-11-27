"""Grid mosaics (v4): thin grid lines over the whole Reel, and the next clip revealed tile by
tile. Rewrites the template's base clips in place (inside `analyze`).

1. Grid lines: on frames sampled across the Reel at full size, columns (rows) whose pixels
   stand out from BOTH neighbours two pixels away, on most rows and most frames, are lines.
   Evenly spaced lines give `cols`/`rows`; one `grid` shape layer over the whole Reel draws
   them with their median colour and width.
2. Tile switches: the grid's tiles on the grey proxy; a tile switches on a frame where its
   change is large and several times its change on the frame before.
3. Reveals: switches on consecutive frames (gaps up to `reveal_gap` frames) covering at least
   `reveal_share` of the tiles, never all on one frame (that is a cut), are one reveal. Its
   tile order is the order of each tile's first switch (tiles that never switched go last).
4. The template: one cut at the reveal's first frame, the incoming clip with a `tiles` clip
   opened by the `reveal` preset over the reveal (ADR 0003), the outgoing clip running on
   under it to the reveal's end; boundaries and region pops the cut detector put inside are
   dropped. Tiles that switch more than once
   are a collage of other footage: an UNSUPPORTED_EFFECT warning, not faked.
"""

from __future__ import annotations

import copy
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import torch

from .build import ms
from .grid_collage import add_cell_flashes, add_collages, collage_intervals, restore_column_opening

TIMEOUT_S = 600


@dataclass(frozen=True)
class Grid:
    cols: int
    rows: int
    color: str
    width: float  # of the frame height


def _frames(src: Path, picks: list[int], fps: int, width: int, height: int) -> torch.Tensor:
    out = []
    for f in picks:
        data = subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{f / fps:.4f}", "-i", str(src),
             "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
            capture_output=True, check=True, timeout=TIMEOUT_S,
        ).stdout  # fmt: skip
        if len(data) == width * height * 3:
            out.append(torch.frombuffer(bytearray(data), dtype=torch.uint8).view(height, width, 3))
    return torch.stack(out) if out else torch.zeros(0, height, width, 3, dtype=torch.uint8)


def line_positions(profile: torch.Tensor, min_share: float) -> list[int]:
    """Pure: indices where a thin line stands out (`profile`: share of rows/frames, per index)."""
    hot = (profile >= min_share).nonzero().flatten().tolist()
    out: list[int] = []
    for x in hot:
        if out and x - out[-1] <= 2:
            continue  # the same line, one or two pixels wide
        out.append(x)
    return out


def even_split(lines: list[int], size: int, tolerance: float) -> int | None:
    """Pure: the number of equal cells the lines cut `size` into, or None when they are not
    evenly spaced (texture, a strip edge)."""
    if len(lines) < 2:
        return None
    for n in range(len(lines) + 1, 17):
        step = size / n
        expected = [round(step * k) for k in range(1, n)]
        if all(any(abs(x - e) <= tolerance * step for x in lines) for e in expected) and all(
            any(abs(x - e) <= tolerance * step for e in expected) for x in lines
        ):
            return n
    return None


def _line_hits(rgb: torch.Tensor, contrast: float) -> tuple[torch.Tensor, torch.Tensor]:
    """Per column and per row of one frame (h, w, 3): share of it that looks like a thin line."""
    g = rgb.float() @ torch.tensor([0.299, 0.587, 0.114])
    # a thin line differs from both neighbours two pixels away, the same way
    vx = (g[:, 2:-2] - g[:, :-4]).sign() * (g[:, 2:-2] - g[:, 4:]).sign()
    dx = torch.minimum((g[:, 2:-2] - g[:, :-4]).abs(), (g[:, 2:-2] - g[:, 4:]).abs())
    vy = (g[2:-2, :] - g[:-4, :]).sign() * (g[2:-2, :] - g[4:, :]).sign()
    dy = torch.minimum((g[2:-2, :] - g[:-4, :]).abs(), (g[2:-2, :] - g[4:, :]).abs())
    cols = ((vx > 0) & (dx > contrast)).float().mean(dim=0)
    return cols, ((vy > 0) & (dy > contrast)).float().mean(dim=1)


def find_grid(
    src: Path, width: int, height: int, fps: int, frames: int, cfg: dict[str, Any]
) -> Grid | None:
    picks = [
        round(k * (frames - 1) / (cfg["line_samples"] - 1)) for k in range(cfg["line_samples"])
    ]
    rgb = _frames(src, picks, fps, width, height)
    if len(rgb) == 0:
        return None
    # a frame at a time: the float copies of every sampled 1080p frame at once took 1.9 GB
    hits = [_line_hits(frame, cfg["line_contrast"]) for frame in rgb]
    col_hit = torch.stack([c for c, _ in hits])  # (frames, width-4)
    row_hit = torch.stack([r for _, r in hits])  # (frames, height-4)
    share = cfg["line_share"]
    xs = [x + 2 for x in line_positions(col_hit.median(dim=0).values, share)]
    ys = [y + 2 for y in line_positions(row_hit.median(dim=0).values, share)]
    cols, rows = (
        even_split(xs, width, cfg["even_tolerance"]),
        even_split(ys, height, cfg["even_tolerance"]),
    )
    if cols is None or rows is None:
        return None
    line_px = torch.cat([rgb[:, :, x].reshape(-1, 3) for x in xs]).float().median(dim=0).values
    color = "#" + "".join(f"{int(v):02X}" for v in line_px.tolist())
    return Grid(cols, rows, color, round(1.5 / height, 4))


def tile_changes(grey: torch.Tensor, grid: Grid) -> torch.Tensor:
    """(frames, rows*cols) mean |change| per tile from the frame before (frame 0: zeros)."""
    n, h, w = grey.shape
    diff = torch.zeros(n, grid.rows * grid.cols)
    d = (grey[1:].float() - grey[:-1].float()).abs()
    for r in range(grid.rows):
        for c in range(grid.cols):
            ys, ye = r * h // grid.rows, (r + 1) * h // grid.rows
            xs, xe = c * w // grid.cols, (c + 1) * w // grid.cols
            diff[1:, r * grid.cols + c] = d[:, ys:ye, xs:xe].mean(dim=(1, 2))
    return diff


@dataclass(frozen=True)
class Reveal:
    start: int
    end: int  # exclusive
    order: list[int]
    repeats: int  # tiles that switched more than once (a collage)
    steps: tuple[tuple[int, int], ...] = ()  # frame and cumulative tile count


def reveals(changes: torch.Tensor, cfg: dict[str, Any]) -> list[Reveal]:
    """Pure: tile-by-tile reveals from per-tile changes (see the module docstring). A mosaic
    can reveal clip after clip without a pause: a reveal closes as soon as every tile has
    switched once, and the next one starts on the following switch."""
    n, tiles = changes.shape
    prev = torch.cat([changes[:1], changes[:-1]])
    switched = (changes > cfg["switch_change"]) & (
        changes > cfg["switch_rise"] * prev.clamp_min(1.0)
    )
    frames = [f for f in range(n) if bool(switched[f].any())]
    out: list[Reveal] = []
    first: dict[int, int] = {}
    counts = [0] * tiles
    last = -(10**9)

    def close(end: int) -> None:
        run_frames = sorted(set(first.values()))
        if len(run_frames) >= 3 and len(first) >= cfg["reveal_share"] * tiles:
            order = sorted(first, key=lambda t: (first[t], t))
            order += [t for t in range(tiles) if t not in first]
            steps = tuple((f, sum(t <= f for t in first.values())) for f in run_frames)
            out.append(Reveal(run_frames[0], end, order, sum(c > 1 for c in counts), steps))
        first.clear()
        counts[:] = [0] * tiles

    for f in frames:
        hit = switched[f].nonzero().flatten().tolist()
        if len(hit) >= tiles:
            close(last + 1)  # every tile at once: a cut, not part of a reveal
            last = f
            continue
        if first and f - last > cfg["reveal_gap"]:
            close(last + 1)
        for t in hit:
            first.setdefault(t, f)
            counts[t] += 1
        last = f
        if len(first) == tiles:
            close(f + 1)
    close(last + 1)
    return out


def apply_grid(
    template: dict[str, Any],
    grid: Grid,
    found: list[Reveal],
    fps: int,
    *,
    collage_probe: torch.Tensor | None = None,
) -> None:
    """Rewrite the template for the grid and its reveals (in place).

    In a mosaic the clips change tile by tile, so the cut detector (which needs most of the
    frame to change at once) finds few of them: the base clips are rebuilt. Boundaries are the
    detector's cuts outside every reveal plus each reveal's first frame; a clip runs on under
    the next reveal to its end. The incoming tiles mask follows the observed switch frames.
    Region pops inside a reveal (single tiles changing) are dropped."""
    clips = [la for la in template["layers"] if la["type"] == "video_region" and "cutout" not in la]
    base = sorted((la for la in clips if la.get("zIndex", 0) == 0), key=lambda la: la["startMs"])
    if not base:
        return
    end_all = max(la["endMs"] for la in base)
    windows = [(ms(r.start, fps), min(end_all, ms(r.end, fps)), r)
               for r in found if ms(r.start, fps) < end_all]  # fmt: skip
    cuts = [la["startMs"] for la in base[1:]
            if not any(s <= la["startMs"] < e for s, e, _ in windows)]  # fmt: skip
    starts = sorted({base[0]["startMs"], *cuts, *(s for s, _, _ in windows)})
    reveal_at = {s: (e, r) for s, e, r in windows}
    proto = base[0]
    rebuilt = []
    for n, start in enumerate(starts):
        nxt = starts[n + 1] if n + 1 < len(starts) else end_all
        end = reveal_at[nxt][0] if nxt in reveal_at else nxt  # on under the next reveal
        la = copy.deepcopy(proto)
        slot_id = f"grid_shot_{n + 1:03d}"
        la["id"], la["startMs"], la["endMs"] = f"grid_clip_{n + 1:03d}", start, end
        la["slot"]["slotId"] = slot_id
        la["slot"]["signature"]["minContinuousMs"] = end - start
        la["slot"]["signature"]["refFrames"] = [
            f"emb:ref/{slot_id}_{k}" for k in ("start", "mid", "end")
        ]
        for key in ("presets", "tracks", "clip", "slices"):
            la.pop(key, None)
        la["effects"] = []
        if start in reveal_at:
            e, r = reveal_at[start]
            e = min(e, end)
            la["clip"] = {"shape": "tiles", "cols": grid.cols, "rows": grid.rows, "order": r.order}
            if r.steps:
                # The renderer shows floor(progress * tile count) + 1 cells.
                size = grid.rows * grid.cols
                keys = [
                    {"tMs": ms(frame, fps) - start, "v": (count - 0.5) / size, "ease": "hold"}
                    for frame, count in r.steps
                    if ms(frame, fps) < e
                ]
                la["tracks"] = {"clipProgress": [*keys, {"tMs": e - start, "v": 1, "ease": "hold"}]}
            else:
                la["presets"] = [{"name": "reveal", "fromMs": 0, "toMs": e - start}]
        rebuilt.append(la)
    pops = {la["id"] for la in clips if la.get("zIndex", 0) > 0
            and any(la["startMs"] < e and la["endMs"] > s for s, e, _ in windows)}  # fmt: skip
    gone = {la["id"] for la in base} | pops
    others = [la for la in template["layers"] if la["id"] not in gone]
    lines = {
        "id": "grid_lines", "type": "shape", "startMs": 0, "endMs": end_all,
        "zIndex": 5,  # over the footage, under the text
        "fill": {"kind": "grid", "color": grid.color, "cols": grid.cols, "rows": grid.rows,
                 "width": grid.width},
    }  # fmt: skip
    template["layers"] = [*rebuilt, lines, *others]
    template["warnings"] = [w for w in template["warnings"] if w.get("layerId") not in gone]
    for la in rebuilt:
        hit = reveal_at.get(la["startMs"])
        if hit and hit[1].repeats:
            template["warnings"].append({
                "code": "UNSUPPORTED_EFFECT", "layerId": la["id"],
                "message": f"{hit[1].repeats} tiles of this grid reveal show other footage before "
                "the clip (a photo collage); only the reveal order is reproduced.",
            })  # fmt: skip
    for la in rebuilt:
        for k in [*la["geometry"]["keyframes"], *(la.get("mask") or {}).get("keyframes", [])]:
            k["tMs"] = min(k["tMs"], la["endMs"] - la["startMs"])

    if collage_probe is not None and (grid.cols, grid.rows) == (3, 3):
        collages = collage_intervals(collage_probe, tile_changes(collage_probe, grid), fps)
        if collages:
            restore_column_opening(template, collage_probe, fps)
            add_collages(template, collages, fps)
            add_cell_flashes(template, collage_probe, collages, fps)
