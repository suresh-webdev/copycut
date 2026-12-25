"""Blur transitions: swipes, zoom blurs and defocus between two shots.

A blurred frame keeps little edge detail. Each candidate blur is drawn on a sharp frame of the
same shot exactly as the renderer draws it, and the one that leaves the same detail wins, so
the numbers written are the renderer's own.
"""

from __future__ import annotations

import copy
import itertools
import math
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import torch
import torch.nn.functional as nnf

from copycut_schema.preset_ops import move_layer_edges
from copycut_schema.presets import RANGE

from . import strip_runs, tile_reveals
from .build import ms

TIMEOUT_S = 600
TAPS = 13  # MotionSmear.tsx averages this many shifted copies
ZOOMS = 8  # VideoRegion.tsx averages the picture with 7 enlarged copies of it
TRACK = {"motion": "motionSmear", "radial": "radialSmear", "blur": "blur"}


@dataclass(frozen=True)
class Smear:
    start: int
    end: int  # exclusive
    cut: int  # first frame of the next shot
    new_cut: bool  # no boundary was found there before
    out: tuple[str, float, tuple[float, ...]] | None  # kind, angle, strength per frame
    in_: tuple[str, float, tuple[float, ...]] | None


def decode(src: Path, width: int, height: int, small: int) -> torch.Tensor:
    tall = round(small * height / width / 2) * 2
    raw = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", str(src),
         "-vf", f"scale={small}:{tall}:flags=area", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        capture_output=True, check=True, timeout=TIMEOUT_S,
    ).stdout  # fmt: skip
    return torch.frombuffer(bytearray(raw), dtype=torch.uint8).view(-1, tall, small)


def detail(frames: torch.Tensor) -> torch.Tensor:
    """(n, 6) edge energy along 0, 45, 90 and 135 degrees, out from the centre and around it."""
    n, h, w = frames.shape
    ys, xs = torch.meshgrid(
        torch.arange(1, h - 1) - h / 2, torch.arange(1, w - 1) - w / 2, indexing="ij"
    )
    far = (xs**2 + ys**2).sqrt().clamp(min=1)
    cx, cy = xs / far, ys / far
    out = []
    for a in range(0, n, 100):
        f = frames[a : a + 100].float()
        gx = (f[:, 1:-1, 2:] - f[:, 1:-1, :-2]) / 2
        gy = (f[:, 2:, 1:-1] - f[:, :-2, 1:-1]) / 2
        xx, yy, xy = (gx * gx).mean((1, 2)), (gy * gy).mean((1, 2)), (gx * gy).mean((1, 2))
        radial = ((gx * cx + gy * cy) ** 2).mean((1, 2))
        around = ((gy * cx - gx * cy) ** 2).mean((1, 2))
        both = (xx + yy) / 2
        out.append(torch.stack([xx, both + xy, yy, both - xy, radial, around], 1))
    return torch.cat(out)


def levels(total: torch.Tensor, window: int) -> torch.Tensor:
    """Per frame: detail kept, against the sharper side around it (1 = as sharp)."""
    n = len(total)
    out = torch.ones(n)
    for f in range(n):
        before = total[max(0, f - window) : max(1, f - 3)].median()
        after = total[min(n - 1, f + 4) : min(n, f + window + 1)].median()
        out[f] = total[f] / torch.maximum(before, after).clamp(min=1)
    return out


def episodes(level: list[float], flat: list[bool], cfg: dict[str, Any]) -> list[tuple[int, int]]:
    """Runs of blurred frames. A plain white or black frame has no detail either: not blur."""
    out: list[tuple[int, int]] = []
    f, n = 0, len(level)
    while f < n:
        if level[f] >= cfg["blurred"] or flat[f]:
            f += 1
            continue
        a = b = f
        while a > 0 and level[a - 1] < cfg["softening"] and not flat[a - 1]:
            a -= 1
        while b + 1 < n and level[b + 1] < cfg["softening"] and not flat[b + 1]:
            b += 1
        deep = min(level[a : b + 1]) <= cfg["deep"]
        if deep and cfg["min_frames"] <= b + 1 - a <= cfg["max_frames"]:
            out.append((a, b + 1))
        f = b + 1
    return out


def ramps(towards: list[float], cfg: dict[str, Any]) -> bool:
    """Detail that drains away towards the shot change. A shot that is just soft stays level."""
    if len(towards) < cfg["min_frames"]:
        return False
    rises = sum(b > a * 1.15 for a, b in itertools.pairwise(towards))
    return rises <= 1 and min(towards[-2:]) <= towards[0] * cfg["ramp"]


def draw(frame: torch.Tensor, kind: str, strength: float, angle: float) -> torch.Tensor:
    """`frame` (h, w floats) as the renderer would blur it; strength in `frame` pixels
    (radial: 0-1)."""
    h, w = frame.shape
    if kind == "blur":
        reach = max(1, round(3 * strength))
        xs = torch.arange(-reach, reach + 1).float()
        k = torch.exp(-(xs**2) / (2 * strength**2))
        k = k / k.sum()
        pad = nnf.pad(frame[None, None], (reach, reach, reach, reach), mode="replicate")
        return nnf.conv2d(nnf.conv2d(pad, k.view(1, 1, 1, -1)), k.view(1, 1, -1, 1))[0, 0]
    if kind == "motion":
        thetas = []
        dx, dy = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        for i in range(TAPS):
            at = strength * (i / (TAPS - 1) - 0.5)
            thetas.append([[1.0, 0.0, 2 * dx * at / w], [0.0, 1.0, 2 * dy * at / h]])
    else:
        thetas = [
            [[1 / (z := 1 + 0.32 * strength * i / (ZOOMS - 1)), 0.0, 0.0], [0.0, 1 / z, 0.0]]
            for i in range(ZOOMS)
        ]
    theta = torch.tensor(thetas)
    grid = nnf.affine_grid(theta, [len(thetas), 1, h, w], align_corners=False)
    copies = nnf.grid_sample(
        frame.expand(len(thetas), 1, h, w), grid, padding_mode="reflection", align_corners=False
    )
    return copies.mean(0)[0]


def fit(
    sharp: torch.Tensor, blurred: torch.Tensor, cfg: dict[str, Any]
) -> tuple[str, float, tuple[float, ...]]:
    """(kind, angle, strength per blurred frame) that keeps the detail the frames keep."""
    base = sharp.float()
    clean = detail(base[None])[0].clamp(min=1e-3)
    seen = (detail(blurred) / clean).clamp(min=1e-3).log()
    candidates = [("motion", float(a), float(s)) for a in (0, 45, 90, 135)
                  for s in cfg["motion_px"]]  # fmt: skip
    candidates += [("radial", 0.0, float(s)) for s in cfg["radial"]]
    candidates += [("blur", 0.0, float(s)) for s in cfg["blur_px"]]
    made = torch.stack([draw(base, k, s, a) for k, a, s in candidates])
    kept = (detail(made) / clean).clamp(min=1e-3).log()
    error = ((seen[:, None, :] - kept[None]) ** 2).sum(2)  # (frames, candidates)
    peak = int(seen.sum(1).argmin())
    kind, angle, _ = candidates[int(error[peak].argmin())]
    same = [i for i, (k, a, _) in enumerate(candidates) if (k, a) == (kind, angle)]
    strengths = tuple(candidates[same[int(error[f][same].argmin())]][2] for f in range(len(seen)))
    return kind, angle, strengths


def _alike(a: torch.Tensor, b: torch.Tensor) -> float:
    a, b = a.float().flatten(), b.float().flatten()
    a, b = a - a.mean(), b - b.mean()
    return float((a * b).sum() / (a.norm() * b.norm()).clamp(min=1e-6))


def find(
    frames: torch.Tensor, cuts: list[int], covered: set[int], cfg: dict[str, Any]
) -> list[Smear]:
    """Blur transitions in `frames` (small grey). `cuts`: shot starts already found.
    `covered`: frames another effect explains (flashes, tiles, fades)."""
    total = detail(frames)[:, :4].sum(1)
    level = levels(total, cfg["window_frames"]).tolist()
    kept = total.tolist()
    spread = frames.float().flatten(1).std(1).tolist()
    # a mostly black frame is a wipe or a layout, whose detail comes and goes with its area
    dark = (frames < 16).float().mean((1, 2)).tolist()
    flat = [
        s < cfg["flat_spread"] or d > cfg["dark_share"] or f in covered
        for f, (s, d) in enumerate(zip(spread, dark, strict=True))
    ]
    out = []
    for a, b in episodes(level, flat, cfg):
        if a == 0 or b >= len(frames):
            continue
        before, after = frames[a - 1], frames[b]
        inside = [c for c in cuts if a - 2 <= c <= b + 3]  # a flash can end the blur early
        if inside:
            cut, new = min(inside, key=lambda c: abs(c - (a + b) // 2)), False
        elif _alike(before, after) < cfg["same_shot"]:
            # the shots changed inside the blur: from the first frame nearer the next one
            cut = next(
                (f for f in range(a, b) if _alike(frames[f], after) > _alike(frames[f], before)),
                (a + b) // 2,
            )
            new = True
        else:
            continue  # the camera moved within one shot: part of the footage, not an edit
        leaving = ramps(kept[a:cut], cfg)
        entering = ramps(kept[cut:b][::-1], cfg)
        if not (leaving or entering):
            continue
        out.append(
            Smear(
                a, b, cut, new,
                fit(before, frames[a:cut], cfg) if leaving else None,
                fit(after, frames[cut:b], cfg) if entering else None,
            )
        )  # fmt: skip
    return out


def _keys(
    layer: dict[str, Any], side: tuple[str, float, tuple[float, ...]], first: int, fps: int,
    scale: float, entering: bool,
) -> None:  # fmt: skip
    kind, angle, strengths = side
    name = TRACK[kind]
    zoom = any(u["name"].startswith("zoom_blur") for u in layer.get("presets", []))
    if name in layer.get("tracks", {}) or (kind == "radial" and zoom):
        return
    factor = 1.0 if kind == "radial" else scale
    top = RANGE[name][1]  # a very wide Reel scales a long swipe past it
    values = [min(top, round(s * factor, 2)) for s in strengths]
    at = [ms(first + i, fps) - layer["startMs"] for i in range(len(values))]
    rest = ms(first + (len(values) if entering else -1), fps) - layer["startMs"]
    pairs = [*zip(at, values, strict=True)]
    pairs = [*pairs, (rest, 0)] if entering else [(rest, 0), *pairs]
    length = layer["endMs"] - layer["startMs"]
    keys = [{"tMs": t, "v": v} for t, v in pairs if 0 <= t <= length]
    if not keys:
        return
    tracks = layer.setdefault("tracks", {})
    tracks[name] = keys
    if kind == "motion" and "smearAngle" not in tracks:
        tracks["smearAngle"] = [{"tMs": keys[0]["tMs"], "v": angle}]


def _split_mask(old: dict[str, Any], new: dict[str, Any], at: int) -> None:
    """Share a clip's moving mask between the halves of a split `at` ms into it."""
    keys = old["mask"]["keyframes"]
    a = max((k for k in keys if k["tMs"] <= at), key=lambda k: k["tMs"], default=keys[0])
    b = min((k for k in keys if k["tMs"] > at), key=lambda k: k["tMs"], default=a)
    held = a.get("ease") == "hold" or b is a
    part = 0.0 if held else (at - a["tMs"]) / (b["tMs"] - a["tMs"])
    middle = {**a, **{p: round(a[p] + (b[p] - a[p]) * part, 4) for p in ("x", "y", "w", "h")}}
    old["mask"] = {"keyframes": [*(k for k in keys if k["tMs"] < at), {**middle, "tMs": at}]}
    later = [{**k, "tMs": k["tMs"] - at} for k in keys if k["tMs"] > at]
    new["mask"] = {"keyframes": [{**middle, "tMs": 0}, *later]}


def apply(template: dict[str, Any], found: list[Smear], fps: int, scale: float) -> None:
    """Write each transition on the clip it leaves and the clip it enters, splitting the clip
    where the next shot started inside the blur. `scale`: 1080-high pixels per small pixel."""
    layers = template["layers"]
    for smear in found:
        cut = ms(smear.cut, fps)
        base = [la for la in layers if la["type"] == "video_region" and not la.get("zIndex")]
        if smear.new_cut:
            old = next((la for la in base if la["startMs"] < cut < la["endMs"]), None)
            # splitting would leave keyframes outside one half
            if old is None or "tracks" in old:
                continue
            if len(old["geometry"]["keyframes"]) > 1:
                continue
            new = copy.deepcopy(old)
            new["id"] = f"{old['id']}_s{smear.cut}"
            new["slot"]["slotId"] = slot = f"{old['slot']['slotId']}_s{smear.cut}"
            new["slot"]["signature"]["refFrames"] = [
                f"emb:ref/{slot}_{part}" for part in ("start", "mid", "end")
            ]
            new.pop("startBeat", None)
            end = old["endMs"]
            move_layer_edges(old, old["startMs"], cut)
            move_layer_edges(new, cut, end)
            if "mask" in old:
                _split_mask(old, new, cut - old["startMs"])
            for layer in (old, new):
                layer["slot"]["signature"]["minContinuousMs"] = layer["endMs"] - layer["startMs"]
            layers.insert(layers.index(old) + 1, new)
        else:
            old = next((la for la in base if abs(la["endMs"] - cut) <= ms(1, fps)), None)
            new = next((la for la in base if abs(la["startMs"] - cut) <= ms(1, fps)), None)
        if smear.out and old is not None:
            _keys(old, smear.out, smear.start, fps, scale, entering=False)
        if smear.in_ and new is not None:
            _keys(new, smear.in_, smear.cut, fps, scale, entering=True)


def add_transitions(
    template: dict[str, Any], src: Path, size: tuple[int, int], fps: int, frames: int,
    grid_cfg: dict[str, Any], cfg: dict[str, Any],
) -> None:  # fmt: skip
    """Find tile reveals and blurs, then join columns that reveal one shot."""
    tile_reveals.add(template, src, size, fps, frames, grid_cfg)
    layers = template["layers"]
    cuts = sorted(
        {
            round(la["startMs"] * fps / 1000)
            for la in layers
            if la["type"] == "video_region" and not la.get("zIndex")
        }
    )
    covered = {
        f
        for la in layers
        if la["type"] == "shape"
        for f in range(round(la["startMs"] * fps / 1000), round(la["endMs"] * fps / 1000))
    }
    small = decode(src, *size, cfg["width"])[:frames]
    found = find(small, cuts, covered, cfg)
    before = {la["id"]: set(la.get("tracks", {})) for la in layers}
    apply(template, found, fps, 1080 / small.shape[1])
    strip_runs.merge_joining_columns(template, small, fps, grid_cfg)
    for layer in template["layers"]:
        if set(layer.get("tracks", {})) - before.get(layer["id"], set()) & set(TRACK.values()):
            template["warnings"].append(
                {
                    "code": "LOW_CONFIDENCE",
                    "layerId": layer["id"],
                    "message": "A blur transition was estimated from lost detail; check its "
                    "kind and strength.",
                }
            )
