"""Insets: footage that pops in over a running clip without spanning the frame's height (a ring
of cells around the subject, full-width rows, a centred picture-in-picture).

A pop is a frame whose changed pixels fill one rectangle while the rest changes no more than
before. It lasts until its own box changes again (the inset leaves), later pops cover it, or a
full cut. Quality over coverage: an inset is kept only when it sits on the frame's halves, thirds
or quarters (or is centred) and still shows a border against its surroundings at both ends of
its life, read on a larger frame. Tiles revealing ONE incoming picture lose that border as their
neighbours arrive, flat colour bars and flashes are not footage, and a cut inside a letterbox is
not an inset. A detector "cut" on a frame that only an inset explains is dropped.
"""

from __future__ import annotations

import copy
import subprocess
from collections.abc import Callable, Collection
from pathlib import Path
from typing import Any, NamedTuple

import torch

from copycut_schema.preset_ops import move_layer_edges

from . import cutouts
from .build import ms
from .effects import Flash

# panels sit on these shares of the frame
LAYOUT = (0.0, 0.25, 1 / 3, 0.5, 2 / 3, 0.75, 1.0)
SEAM_REACH = 3  # px either side of a box edge searched for its border on the larger frame
SEAM_CAP = 4.0  # one very strong side must not hide a missing one


class Box(NamedTuple):
    """Proxy pixels, end-exclusive."""

    x0: int
    y0: int
    x1: int
    y1: int


class Inset(NamedTuple):
    start: int
    end: int
    box: Box
    frames: tuple[int, ...]  # frames whose change this inset explains (its pop, its leaving)


def _run(hot: list[bool]) -> tuple[int, int] | None:
    best: tuple[int, int] | None = None
    start: int | None = None
    for i, on in enumerate([*hot, False]):
        if on and start is None:
            start = i
        if not on and start is not None:
            if best is None or i - start > best[1] - best[0]:
                best = (start, i)
            start = None
    return best


def _area(b: Box) -> int:
    return (b.x1 - b.x0) * (b.y1 - b.y0)


def _fill(mask: torch.Tensor, b: Box) -> float:
    return float(mask[b.y0 : b.y1, b.x0 : b.x1].float().mean())


def _overlap(a: Box, b: Box) -> int:
    return max(0, min(a.x1, b.x1) - max(a.x0, b.x0)) * max(0, min(a.y1, b.y1) - max(a.y0, b.y0))


def _same(a: Box, b: Box, min_iou: float) -> bool:
    inter = _overlap(a, b)
    return inter / (_area(a) + _area(b) - inter) >= min_iou


def rect_at(changed: torch.Tensor, f: int, cfg: dict[str, Any]) -> tuple[Box, float] | None:
    """The rectangle frame f's changed pixels fill (and its filled share) while the rest of the
    frame changes no more than on the frame before."""
    m = changed[f].float()
    height, width = m.shape
    if float(m.mean()) < cfg["min_area"] * cfg["fill"]:
        return None
    rows = (0, height)
    cols = (0, width)
    for _ in range(3):
        # each profile is read inside the other's run: a title changing elsewhere on the same
        # frame (v13's first cell) does not blur the box
        across = m[rows[0] : rows[1]].mean(0)
        c = _run((across >= 0.5 * across.max()).tolist())
        if c is None:
            return None
        down = m[:, c[0] : c[1]].mean(1)
        r = _run((down >= 0.5 * down.max()).tolist())
        if r is None:
            return None
        rows, cols = r, c
    box = Box(cols[0], rows[0], cols[1], rows[1])
    rest = height * width - _area(box)
    if not cfg["min_area"] <= _area(box) / (height * width) <= cfg["max_area"]:
        return None
    inside = _fill(m, box)
    outside = (float(m.sum()) - inside * _area(box)) / rest
    prev = changed[f - 1]
    before = (float(prev.sum()) - _fill(prev, box) * _area(box)) / rest
    if inside < cfg["fill"] or outside > min(before, cfg["busy"]) + cfg["outside"]:
        return None
    return box, inside


def pops(changed: torch.Tensor, luma: torch.Tensor, cfg: dict[str, Any]) -> dict[int, Box]:
    """Frames where such a rectangle appears: its box was quiet the frame before, and the rest
    of the frame is not the dark background (that is a cut inside a letterbox)."""
    out: dict[int, Box] = {}
    for f in range(1, len(changed)):
        hit = rect_at(changed, f, cfg)
        if hit is None:
            continue
        box, inside = hit
        if _fill(changed[f - 1], box) > cfg["rise"] * inside:
            continue
        rest = luma[f].numel() - _area(box)
        around = float(luma[f].sum() - luma[f, box.y0 : box.y1, box.x0 : box.x1].sum()) / rest
        if around >= cfg["dark"]:
            out[f] = box
    return out


def _left(changed: torch.Tensor, f: int, b: Box, cfg: dict[str, Any]) -> bool:
    """The whole box changed at once (each half of it, so a panel covering one side does not
    count) after a quiet frame: the inset left, or its footage was replaced."""
    my, mx = (b.y0 + b.y1) // 2, (b.x0 + b.x1) // 2
    halves = (Box(b.x0, b.y0, mx, b.y1), Box(mx, b.y0, b.x1, b.y1),
              Box(b.x0, b.y0, b.x1, my), Box(b.x0, my, b.x1, b.y1))  # fmt: skip
    spread = min(_fill(changed[f], h) for h in halves)
    return bool(
        spread >= cfg["leave_fill"]
        and _fill(changed[f - 1], b) <= cfg["rise"] * _fill(changed[f], b)
    )


def spans(
    changed: torch.Tensor,
    found: dict[int, Box],
    cuts: Collection[int],
    covers: list[tuple[int, Box]],
    cfg: dict[str, Any],
) -> list[Inset]:
    """Each pop with the frame that ends it. `cuts` are full cuts (pop frames excluded);
    `covers` are other panels arriving (column pops), which hide what lies under them."""
    frames, height, _ = changed.shape
    cover_at: dict[int, list[Box]] = {}
    for f, box in covers:
        cover_at.setdefault(f, []).append(box)
    live: list[dict[str, Any]] = []
    done: list[Inset] = []

    def close(o: dict[str, Any], f: int, explained: bool) -> None:
        live.remove(o)
        done.append(Inset(o["start"], f, o["box"], (*o["frames"], *([f] if explained else []))))

    for f in range(1, frames + 1):
        if f in cuts or f == frames:
            for o in list(live):
                close(o, f, False)
            if f == frames:
                break
        gone: list[Box] = []
        for o in list(live):
            if f - o["pop"] > cfg["settle_frames"]:
                if _left(changed, f, o["box"], cfg):
                    gone.append(o["box"])
                    close(o, f, True)
                continue
            # an inset arrives washed out for a frame or two (v7's rows: two or three); the
            # clip starts on the last of them, and the first may show only part of the box
            grown = rect_at(changed, f, cfg)
            if (
                grown is not None
                and _overlap(o["box"], grown[0]) >= cfg["cover"] * _area(o["box"])
                and (grown[0].y1 - grown[0].y0) / height < cfg["column_height"]
            ):
                o["box"] = grown[0]
                o["hidden"] = torch.zeros(_area(grown[0]), dtype=torch.bool)
            if _fill(changed[f], o["box"]) >= cfg["settle_fill"]:
                o["start"] = f
                o["frames"].append(f)
        new = found.get(f)
        for box in [*cover_at.get(f, []), *([new] if new else [])]:
            for o in list(live):
                b = o["box"]
                if f - o["pop"] <= cfg["settle_frames"] and _same(b, box, cfg["same_box"]):
                    continue
                hidden = o["hidden"].view(b.y1 - b.y0, b.x1 - b.x0)
                hidden[
                    max(box.y0, b.y0) - b.y0 : max(0, min(box.y1, b.y1) - b.y0),
                    max(box.x0, b.x0) - b.x0 : max(0, min(box.x1, b.x1) - b.x0),
                ] = True
                if float(hidden.float().mean()) >= cfg["cover"]:
                    close(o, f, False)
        if (
            new is not None
            and (new.y1 - new.y0) / height < cfg["column_height"]  # taller: a column pop
            and not any(_same(o["box"], new, cfg["same_box"]) for o in live)
            and not any(_same(b, new, cfg["same_box"]) for b in gone)
        ):
            live.append({"pop": f, "start": f, "box": new, "frames": [f],
                         "hidden": torch.zeros(_area(new), dtype=torch.bool)})  # fmt: skip
    return sorted(i for i in done if i.end - i.start >= cfg["min_frames"])


def on_layout(b: Box, width: int, height: int, tol: float) -> bool:
    """Every edge on a half, third or quarter of the frame, or the box centred with a margin
    all round."""
    edges = (b.x0 / width, b.x1 / width, b.y0 / height, b.y1 / height)
    if all(min(abs(v - q) for q in LAYOUT) <= tol for v in edges):
        return True
    centred = abs(edges[0] + edges[1] - 1) <= 2 * tol and abs(edges[2] + edges[3] - 1) <= 2 * tol
    return centred and edges[0] > tol and edges[2] > tol


def is_footage(luma: torch.Tensor, inset: Inset, cfg: dict[str, Any]) -> bool:
    """Textured picture in the box both under the pop and in the inset: a colour bar, a flash
    or the dark background arriving or leaving is not footage over a running clip."""
    b = inset.box
    crops = [luma[f, b.y0 : b.y1, b.x0 : b.x1] for f in (inset.frames[0] - 1, inset.start)]
    return all(float(c.mean()) >= cfg["dark"] and float(c.std()) >= cfg["flat"] for c in crops)


def seam(grey: torch.Tensor, b: Box, sx: float, sy: float) -> float:
    """How clearly the box is bordered on a larger grey frame (`sx`, `sy` times the proxy):
    per inner side, the median luma step across its best line near the edge over the mean step
    of the lines around it; the mean over the sides. A side on the frame's edge has none."""
    g = grey.float()
    height, width = g.shape
    x0, x1, y0, y1 = round(b.x0 * sx), round(b.x1 * sx), round(b.y0 * sy), round(b.y1 * sy)
    pad = SEAM_REACH + 3
    wide, tall = g[:, x0 + SEAM_REACH : x1 - SEAM_REACH], g[y0 + SEAM_REACH : y1 - SEAM_REACH].T
    sides = [(strip, at) for strip, at, size in ((wide, y0, height), (wide, y1, height),
                                                 (tall, x0, width), (tall, x1, width))
             if pad <= at <= size - pad]  # fmt: skip
    ratios = []
    for strip, at in sides:
        lines = strip[at - pad : at + pad]
        steps = (lines[1:] - lines[:-1]).abs().median(dim=1).values
        k = int(steps[2:-2].argmax()) + 2
        around = float(steps.sum() - steps[k - 1 : k + 2].sum()) / (len(steps) - 3)
        ratios.append(min(float(steps[k]) / (around + 1.0), SEAM_CAP))
    return sum(ratios) / len(ratios) if ratios else 0.0


def find(
    frames: torch.Tensor,
    cuts: Collection[int],
    covers: list[tuple[int, Box]],
    skip: Collection[int],
    cfg: dict[str, Any],
    read_grey: Callable[[list[int]], torch.Tensor],
) -> list[Inset]:
    """Insets in (T, H, W, 3) proxy frames. `skip` frames belong to another effect (white
    flashes); `read_grey` returns the given frames larger, in grey, for the border check."""
    changed = cutouts.change_maps(frames) > cfg["pixel_change"]
    luma = frames.sum(-1, dtype=torch.float32) / 3  # no float copy of the colour frames
    _, height, width = luma.shape
    found = {f: b for f, b in pops(changed, luma, cfg).items() if f not in skip}
    real_cuts = {c for c in cuts if c not in found}
    candidates = [
        i
        for i in spans(changed, found, real_cuts, covers, cfg)
        if on_layout(i.box, width, height, cfg["snap"]) and is_footage(luma, i, cfg)
    ]
    if not candidates:
        return []

    def ends(i: Inset) -> tuple[list[int], list[int]]:
        n = min(cfg["seam_frames"], i.end - i.start)
        return list(range(i.start, i.start + n)), list(range(i.end - n, i.end))

    need = sorted({f for i in candidates for part in ends(i) for f in part})
    grey = read_grey(need)
    sx, sy = grey.shape[2] / width, grey.shape[1] / height
    out = []
    for i in candidates:
        # the median over a few frames at each end; tiles of one picture have lost theirs by
        # the end, when the neighbours are in
        scores = [
            sorted(seam(grey[need.index(f)], i.box, sx, sy) for f in part)[len(part) // 2]
            for part in ends(i)
        ]
        if min(scores) >= cfg["seam"]:
            out.append(i)
    return out


def relative(b: Box, width: int, height: int, tol: float) -> dict[str, float]:
    def snap(v: float) -> float:
        q = min(LAYOUT, key=lambda q: abs(q - v))
        return q if abs(q - v) <= tol else v

    x0, x1, y0, y1 = (
        snap(b.x0 / width),
        snap(b.x1 / width),
        snap(b.y0 / height),
        snap(b.y1 / height),
    )
    return {"x": round(x0, 4), "y": round(y0, 4), "w": round(x1 - x0, 4), "h": round(y1 - y0, 4)}


def add_layers(
    template: dict[str, Any], insets: list[Inset], size: tuple[int, int], fps: int, tol: float
) -> None:
    """One video_region per inset above every clip (in place), shaped like the clip it covers;
    base clips that only began on a frame an inset explains are merged into the one before."""
    clips = [la for la in template["layers"] if la["type"] == "video_region" and "cutout" not in la]
    base = sorted((la for la in clips if la.get("zIndex", 0) == 0), key=lambda la: la["startMs"])
    if not base or not insets:
        return
    explained = {ms(f, fps) for i in insets for f in i.frames}
    gone: set[str] = set()
    kept = [base[0]]
    for la in base[1:]:
        if la["startMs"] in explained and kept[-1]["endMs"] == la["startMs"]:
            move_layer_edges(kept[-1], kept[-1]["startMs"], la["endMs"])
            kept[-1]["slot"]["signature"]["minContinuousMs"] = la["endMs"] - kept[-1]["startMs"]
            gone.add(la["id"])
        else:
            kept.append(la)
    top = max(la.get("zIndex", 0) for la in clips)
    new = []
    for n, i in enumerate(insets, 1):
        start, end = ms(i.start, fps), ms(i.end, fps)
        under = next((la for la in kept if la["startMs"] <= start < la["endMs"]), None)
        if under is None:
            continue
        la = copy.deepcopy(under)
        for key in ("presets", "tracks", "clip", "slices", "mask"):
            la.pop(key, None)
        slot_id = f"inset_shot_{n:03d}"
        la.update(id=f"inset_{n:03d}", startMs=start, endMs=end, zIndex=top + 1, effects=[])
        la["slot"]["slotId"] = slot_id
        la["slot"]["signature"]["minContinuousMs"] = end - start
        la["slot"]["signature"]["refFrames"] = [
            f"emb:ref/{slot_id}_{k}" for k in ("start", "mid", "end")
        ]
        first = la["geometry"]["keyframes"][0]
        la["geometry"]["keyframes"] = [{**first, "tMs": 0, **relative(i.box, *size, tol)}]
        new.append(la)
    template["layers"] = [la for la in template["layers"] if la["id"] not in gone] + new
    template["warnings"] = [w for w in template["warnings"] if w.get("layerId") not in gone]


def _grey_frames(src: Path, frames: list[int], width: int, height: int) -> torch.Tensor:
    picked = "+".join(f"eq(n\\,{f})" for f in frames)
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-i", str(src), "-map", "0:v:0", "-an",
           "-vf", f"select={picked},scale={width}:{height}:flags=area",
           "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "gray", "-"]  # fmt: skip
    raw = subprocess.run(cmd, capture_output=True, check=True, timeout=cutouts.TIMEOUT_S).stdout
    return torch.frombuffer(bytearray(raw), dtype=torch.uint8).view(-1, height, width)


def apply_insets(
    template: dict[str, Any], src: Path, width: int, height: int, fps: int,
    flashes: list[Flash], cfg: dict[str, Any],
) -> None:  # fmt: skip
    """Find the Reel's insets and add them to the template (in place)."""
    pw = cfg["proxy_width"]
    ph = round(pw * height / width / 2) * 2
    frames = cutouts.decode(src, f"crop={width // 2 * 2}:{height // 2 * 2}:0:0", pw, ph)

    def frame(t: int) -> int:
        return round(t * fps / 1000)

    clips = [la for la in template["layers"] if la["type"] == "video_region" and "cutout" not in la]
    cuts = {frame(la["startMs"]) for la in clips if la.get("zIndex", 0) == 0}
    covers = []
    for la in clips:
        if la.get("zIndex", 0) > 0:
            k = la["geometry"]["keyframes"][0]
            columns = Box(round(k["x"] * pw), 0, round((k["x"] + k["w"]) * pw), ph)
            covers.append((frame(la["startMs"]), columns))
    skip = {f for fl in flashes for f in range(fl.start - 1, fl.end + 2)}
    scale = cfg["seam_scale"]
    found = find(frames, cuts, covers, skip, cfg,
                 lambda need: _grey_frames(src, need, pw * scale, ph * scale))  # fmt: skip
    add_layers(template, found, (pw, ph), fps, cfg["snap"])
