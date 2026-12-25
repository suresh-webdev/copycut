"""Picture effects on full-frame Reels that the band family never had (v2's beat transition:
the outgoing clip turns negative, a whip blur crosses the cut, the incoming clip starts
negative and turns back).

Detection works on a small luma grid per frame (`profiles.luma_grid`) and a sharpness curve
from the grey proxy, and rewrites the template's base clips (in place, inside `analyze`):

- A frame whose grid is strongly ANTI-correlated with the frame before toggles negative on or
  off. A pair of toggles at most `invert_max_ms` apart is a window shown negative.
- The boundaries the cut detector put inside a window (a negative frame changes as much as a
  cut) collapse to one: the boundary nearest the window's middle is the real cut, or none when
  the same footage turned negative and back.
- The outgoing clip gets a `negative` preset over its part of the window, the incoming one over
  its part (ADR 0003 presets).
- Frames next to the cut much softer than the clips around it are a whip: `zoom_blur_out` on
  the outgoing clip and `zoom_blur_in` on the incoming one, as long as the soft run.
"""

from __future__ import annotations

from itertools import pairwise
from typing import Any, NamedTuple

import torch
import torch.nn.functional as F

from copycut_schema.preset_ops import move_layer_edges

from .build import ms
from .preroll import after_preroll

FRAMES_AT_ONCE = 64  # of the grey proxy, for per-frame measures


def _corr(a: torch.Tensor, b: torch.Tensor) -> float:
    a, b = a - a.mean(), b - b.mean()
    return float((a * b).sum() / (a.norm() * b.norm() + 1e-6))


def likeness(grid: torch.Tensor, a: int, b: int) -> float:
    """Correlation of frames a and b of a (frames, cells) luma grid."""
    return _corr(grid[a], grid[b])


class Negative(NamedTuple):
    start: int
    end: int  # first frame after the window
    cut: int | None  # the footage cut inside the window (v2's straddle), else None
    lo: int  # the window's shot(s): clips outside [lo, hi) are other footage
    hi: int


def invert_windows(
    grid: torch.Tensor, cuts: list[int], max_frames: int, toggle: float, cut_corr: float
) -> tuple[list[Negative], list[int]]:
    """Pure: the windows shown negative and the cuts hidden next to them. `grid`: (frames,
    cells) luma; `cuts`: the cut detector's frames.

    A toggle flips the picture's polarity; a frame next to one that matches the frame before in
    neither polarity is a cut the detector missed (its rise rule compares with the toggle's full
    change). Within each shot the toggles split it into segments of alternating polarity; the
    smaller side is negative (v33's road: 11 and 13; a shot can start negative, v33's 205).
    A shot with a single toggle is a negative only where that side meets a negative across a
    cut (v2: the outgoing clip turns negative, the incoming one turns back) or a hidden cut;
    else it is a cut to footage that happens to look negative (v6's 307, after an unrelated
    cut at 296)."""
    n = len(grid)
    corr = [1.0] + [_corr(grid[f], grid[f - 1]) for f in range(1, n)]
    toggles = {f for f in range(1, n) if corr[f] <= -toggle}
    hidden = sorted(
        f for f in range(1, n)
        if f not in toggles and (f - 1 in toggles or f + 1 in toggles) and abs(corr[f]) < cut_corr
    )  # fmt: skip
    bounds = sorted({0, n, *hidden, *(c for c in cuts if c not in toggles and 0 < c < n)})
    parts: list[tuple[int, int, bool, int, int]] = []  # start, end, lone, shot start, shot end
    for s, e in pairwise(bounds):
        inner = sorted(t for t in toggles if s < t < e)
        if not inner:
            continue
        edges = [s, *inner, e]
        segs = list(pairwise(edges))
        sides = [segs[0::2], segs[1::2]]
        sides = [side for side in sides if all(b - a <= max_frames for a, b in side)]
        if not sides:
            continue
        side = min(sides, key=lambda side: sum(b - a for a, b in side))
        # a lone toggle next to a hidden cut: the shot starts (or ends) negative right at it
        lone = len(inner) == 1 and not ({side[0][0], side[-1][1]} & set(hidden))
        parts.extend((a, b, lone, s, e) for a, b in side)
    parts.sort()
    out: list[Negative] = []
    i = 0
    while i < len(parts):
        a, b, lone, lo, hi = parts[i]
        nxt = parts[i + 1] if i + 1 < len(parts) else None
        if nxt is not None and b == hi == nxt[0] == nxt[3] and (lone or nxt[2]):
            out.append(Negative(a, nxt[1], b, lo, nxt[4]))  # straddles the cut at b
            i += 2
            continue
        if not lone:
            out.append(Negative(a, b, None, lo, hi))
        i += 1
    return out, hidden


def late_cuts(
    grid: torch.Tensor, cuts: list[int], blocked: set[int], same: float, cut_corr: float,
    reach: int,
) -> list[int]:  # fmt: skip
    """Pure: `cuts` with each cut moved off an effect's onset. A cut frame that still shows the
    shot before it (correlation >= `same`: only its light or grade jumped, which changes as
    many pixels as a cut) is where an effect starts on the outgoing clip; the footage changes
    on the first of the next `reach` frames matching the frame before in neither polarity
    (v14's 70: the flash starts on the old shot, 71 is the new one). Nothing moves across
    another boundary or off a `blocked` frame (negative windows keep their own cuts)."""
    n = len(grid)
    out: list[int] = []
    for c in cuts:
        target = c
        if 0 < c < n and c not in blocked and _corr(grid[c], grid[c - 1]) >= same:
            limit = min([n, c + reach + 1, *(b for b in {*cuts, *blocked} if b > c)])
            breaks = [abs(_corr(grid[f], grid[f - 1])) for f in range(c + 1, limit)]
            if breaks and min(breaks) <= cut_corr:
                target = c + 1 + breaks.index(min(breaks))
        out.append(target)
    return sorted(set(out))


def cuts_after_whiteout(
    lit: torch.Tensor, cuts: list[int], blocked: set[int], bright: float, flat: float, reach: int
) -> list[int]:
    """Pure: `cuts` with each cut on a white-out, or up to `reach` frames before one, moved to
    the first frame after it. A white-out is a frame of the footage box (`lit`: frames, rows,
    cols) that is bright and flat: a burn or flash at its peak hides the footage, so the new
    shot is first seen when it clears, and the change just before it is the effect coming on
    over the old shot (v25: a hard grade at 228, white at 229, the next shot from 230). A cut
    already there absorbs the moved one; `blocked` frames keep theirs."""
    flatness = lit.flatten(1)
    white = ((flatness.mean(1) >= bright) & (flatness.std(1) <= flat)).tolist()
    n = len(white)
    out: set[int] = set()
    for c in cuts:
        first = next((f for f in range(c, min(n, c + reach + 1)) if white[f]), None)
        if first is None or c in blocked:
            out.add(c)
            continue
        clear = next((f for f in range(first, n) if not white[f]), c)
        out.add(clear)
    return sorted(out)


def drop_luma_pulses(
    grid: torch.Tensor, cuts: list[int], blocked: set[int], cfg: dict[str, Any]
) -> list[int]:
    """A single bright or dark frame can interrupt a shot without replacing it."""
    if not cuts:
        return cuts
    samples = grid.float()
    tails = samples.quantile(samples.new_tensor([0.1, 0.9]), dim=1)
    levels = torch.cat((samples.mean(dim=1)[None], tails), dim=0).T
    boundaries = set(cuts) | blocked
    same, minimum = float(cfg["pulse_same"]), float(cfg["pulse_luma"])

    def is_pulse(c: int) -> bool:
        if not 0 < c < len(grid) - 1 or c in blocked or c + 1 in boundaries:
            return False
        if _corr(samples[c - 1], samples[c + 1]) < same:
            return False
        before, flash, after = levels[c - 1 : c + 2]
        brighter = flash - torch.maximum(before, after)
        darker = torch.minimum(before, after) - flash
        return float(torch.maximum(brighter, darker).max()) >= minimum

    return [c for c in cuts if not is_pulse(c)]


def settled_cuts(
    luma: torch.Tensor,
    lit: torch.Tensor,
    grey: torch.Tensor,
    cuts: list[int],
    blocked: set[int],
    cfg: dict[str, Any],
) -> list[int]:
    """Move cuts off effect onsets and drop single-frame light pulses."""
    moved = late_cuts(
        luma, cuts, blocked, cfg["late_cut_same"], cfg["invert_cut_corr"], cfg["late_cut_frames"]
    )
    cleared = cuts_after_whiteout(
        lit, moved, blocked, cfg["whiteout_bright"], cfg["whiteout_flat"], cfg["whiteout_reach"]
    )
    return after_preroll(grey, drop_luma_pulses(luma, cleared, blocked, cfg), blocked, cfg)


def sharpness(grey: torch.Tensor) -> list[float]:
    """Mean |gradient| per frame of a grey proxy (frames, h, w)."""
    k = torch.tensor([[[[-1.0, 0, 1]]]])
    out: list[float] = []
    for a in range(0, grey.shape[0], FRAMES_AT_ONCE):  # the whole Reel in floats is ~1 GB
        g = grey[a : a + FRAMES_AT_ONCE].float().unsqueeze(1)
        gx = F.conv2d(g, k).abs().mean(dim=(1, 2, 3))
        gy = F.conv2d(g, k.transpose(2, 3)).abs().mean(dim=(1, 2, 3))
        out += (gx + gy).tolist()
    return out


def soft_run(sharp: list[float], cut: int, reach: int, drop: float) -> tuple[int, int]:
    """Pure: frames (before, after) the cut that are softer than `drop` x the sharpness of the
    clips either side (median of the `reach` frames beyond the window)."""
    lo, hi = max(0, cut - 3 * reach), min(len(sharp), cut + 3 * reach)
    ref = sorted(sharp[lo : max(lo + 1, cut - reach)] + sharp[min(hi - 1, cut + reach) : hi])
    if not ref:
        return 0, 0
    limit = drop * ref[len(ref) // 2]
    before = 0
    while cut - before - 1 >= 0 and before < reach and sharp[cut - before - 1] < limit:
        before += 1
    after = 0
    while cut + after < len(sharp) and after < reach and sharp[cut + after] < limit:
        after += 1
    return before, after


def apply_flashes(
    template: dict[str, Any], windows: list[Negative], sharp: list[float], fps: int,
    cfg: dict[str, Any],
) -> None:  # fmt: skip
    """Rewrite the base clips around each negative window (see the module docstring)."""
    for a, b, cut, lo, hi in windows:
        base = sorted(
            (la for la in template["layers"]
             if la["type"] == "video_region" and la.get("zIndex", 0) == 0 and "cutout" not in la),
            key=lambda la: la["startMs"],
        )  # fmt: skip
        start_ms, end_ms = ms(a, fps), ms(b, fps)
        # from the clip showing the frame before the window to the one showing the frame after
        # it (the cut detector also cuts where the negative starts and stops), within its shots
        before_ms, after_ms = ms(max(a - 1, lo), fps), ms(min(b + 1, hi), fps)
        touched = [la for la in base if la["startMs"] < after_ms and la["endMs"] > before_ms]
        if not touched:
            continue
        cut_ms = ms(cut, fps) if cut is not None else None
        first, last = touched[0], touched[-1]
        # the incoming clip is the one that runs on after the window
        incoming = last if cut_ms is not None else None
        drop = [la for la in touched if la is not first and la is not incoming]
        if cut_ms is None:
            move_layer_edges(first, first["startMs"], max(la["endMs"] for la in touched))
            _invert(first, start_ms, end_ms)
        else:
            assert incoming is not None  # noqa: S101 - set with cut_ms
            move_layer_edges(first, first["startMs"], cut_ms)
            move_layer_edges(incoming, cut_ms, incoming["endMs"])
            _invert(first, start_ms, cut_ms)
            _invert(incoming, cut_ms, end_ms)
            cut = round(cut_ms * fps / 1000)
            before, after = soft_run(sharp, cut, round(cfg["whip_reach_ms"] * fps / 1000),
                                     cfg["whip_drop"])  # fmt: skip
            if before:
                length = first["endMs"] - first["startMs"]
                _use(first, "zoom_blur_out", length - (cut_ms - ms(cut - before, fps)), length)
            if after:
                _use(incoming, "zoom_blur_in", 0, ms(cut + after, fps) - cut_ms)
        gone = {la["id"] for la in drop}
        template["layers"] = [la for la in template["layers"] if la["id"] not in gone]
        template["warnings"] = [w for w in template["warnings"] if w.get("layerId") not in gone]
    for la in template["layers"]:
        if la["type"] == "video_region":
            for k in [*la["geometry"]["keyframes"], *(la.get("mask") or {}).get("keyframes", [])]:
                k["tMs"] = min(k["tMs"], la["endMs"] - la["startMs"])
            sig = la["slot"]["signature"]
            sig["minContinuousMs"] = min(sig.get("minContinuousMs", 0), la["endMs"] - la["startMs"])


def _invert(layer: dict[str, Any], start_ms: int, end_ms: int) -> None:
    """Add a negative window, clipped to the layer (a clip can turn negative at its start
    and again at its end: one `invert` effect each)."""
    frm = max(0, start_ms - layer["startMs"])
    to = min(layer["endMs"], end_ms) - layer["startMs"]
    if to > frm:
        _use(layer, "negative", frm, to)


def _use(layer: dict[str, Any], name: str, frm: int, to: int) -> None:
    """A registry preset over [frm, to] of the layer (ADR 0003)."""
    layer.setdefault("presets", []).append({"name": name, "fromMs": frm, "toMs": to})


# White flashes (v9, v14, v15, v18): one to three near-white frames on a cut, over the whole
# footage box or one column third of it (v15, v18 light the thirds in turn). A flash changes the
# picture, so the cut detector reads its on and off frames as cuts; and nothing drew it.
# Horizontal bands are not tried: on v14/v15 every top/bottom band hit was a false positive.
UNITS = {"full": (0.0, 1.0), "left": (0.0, 1 / 3), "mid": (1 / 3, 2 / 3), "right": (2 / 3, 1.0)}


class Flash(NamedTuple):
    start: int
    end: int  # first frame after the light, where the picture has settled
    unit: str
    opacity: list[float]  # per frame, measured against the settled picture


def white_flashes(grid: torch.Tensor, cfg: dict[str, Any], fps: int) -> list[Flash]:
    """Pure: the white flashes in `grid` ((frames, rows, cols) luma over the footage box). A flash
    switches ON in one frame: at least `flash_share` of the unit's cells above `flash_bright`,
    `flash_rise` brighter than the frame before, and (for a third) the other thirds unchanged,
    else the whole picture changed (a cut to a bright shot). It ends where, no longer lit, the
    light stops falling (within `flash_settle`): at most `flash_max_ms` later and `flash_rise`
    below its peak. A held white card or a bright sky never switches off, so it is no flash."""
    longest = round(cfg["flash_max_ms"] * fps / 1000)
    cols = grid.shape[2]
    third = [
        grid[:, :, round(k * cols / 3) : round((k + 1) * cols / 3)].mean(dim=(1, 2))
        for k in range(3)
    ]
    out: list[Flash] = []
    taken: set[tuple[int, int]] = set()  # (frame, third) already in a flash
    for name, (lo, hi) in UNITS.items():
        thirds = range(3) if name == "full" else [int(lo * 3)]
        cells = grid[:, :, round(lo * cols) : round(hi * cols)].flatten(1)
        lit = (cells > cfg["flash_bright"]).float().mean(dim=1) >= cfg["flash_share"]
        level = cells.mean(dim=1).tolist()
        f = 1
        while f < len(level) - 1:
            if (
                not lit[f]
                or (f, thirds[0]) in taken
                or level[f] - level[f - 1] < cfg["flash_rise"]
                or any(
                    abs(float(third[k][f] - third[k][f - 1])) >= cfg["flash_rise"] / 2
                    for k in range(3)
                    if k not in thirds
                )
            ):
                f += 1
                continue
            end = f + 1
            while end < len(level) - 1 and lit[end]:  # held (v15), then fading out (v18)
                end += 1
            while end < len(level) - 1 and level[end] > level[end + 1] + cfg["flash_settle"]:
                end += 1
            base = level[end]
            if end - f <= longest and level[f] - base >= cfg["flash_rise"]:
                alpha = [
                    round(min(1.0, (level[k] - base) / (255 - base)), 2) for k in range(f, end)
                ]
                out.append(Flash(f, end, name, alpha))
                taken.update((k, t) for k in range(f, end) for t in thirds)
                f = end
            else:
                f += 1
    return sorted(out)


def drop_flash_cuts(
    cuts: list[int], flashes: list[Flash], grid: torch.Tensor, same: float
) -> list[int]:
    """Pure: remove the cuts a flash made at its first frame and the frame after it when the
    picture either side is one shot (grid correlation at least `same`); a real shot change
    under the flash keeps its cut."""
    gone: set[int] = set()
    for start, end, *_ in flashes:
        if _corr(grid[start - 1].flatten(), grid[end].flatten()) >= same:
            gone.update((start, end))
    return [c for c in cuts if c not in gone]


def add_flash_layers(
    template: dict[str, Any], flashes: list[Flash], fps: int, band: tuple[float, float]
) -> None:
    """A near-white shape over each flash's unit at its measured opacity, frame by frame; `band`
    is the footage box's (y, h) in output units."""
    for fl in flashes:
        lo, hi = UNITS[fl.unit]
        box = {"tMs": 0, "x": lo, "y": band[0], "w": hi - lo, "h": band[1]}
        keys = [
            {"tMs": ms(fl.start + k, fps) - ms(fl.start, fps), "v": max(0.0, a), "ease": "hold"}
            for k, a in enumerate(fl.opacity)
        ]
        template["layers"].append({
            "id": f"flash_{fl.start}_{fl.unit}", "type": "shape", "zIndex": 30,
            "startMs": ms(fl.start, fps), "endMs": ms(fl.end, fps),
            "geometry": {"keyframes": [box]},
            "fill": {"kind": "solid", "color": "#FFF7E8"},
            "tracks": {"opacity": keys},
        })  # fmt: skip


class BandFlash(NamedTuple):
    start: int
    end: int  # first frame after the light
    y0: float  # rows lit, in frame units (full width)
    y1: float
    opacity: list[float]


def band_flashes(grey: torch.Tensor, cfg: dict[str, Any], fps: int) -> list[BandFlash]:
    """Pure: bars along the top or bottom of the frame (`grey`: (frames, rows, cols) luma of the
    whole frame) that light in one frame while the rest holds and go out within `flash_max_ms`:
    v14's red bars around its panel, v7's strips arriving washed out. Lit rows follow the white
    flash rules (`flash_bright`, `flash_share`, `flash_rise`); a band is `band_flash_height`
    of the frame (thinner is a white cut-out at the edge, taller is a full flash)."""
    g = grey.float()
    n, h, _ = g.shape
    lit = (g > cfg["flash_bright"]).float().mean(2) >= cfg["flash_share"]
    rows = g.mean(2)
    longest = round(cfg["flash_max_ms"] * fps / 1000)
    low, high = cfg["band_flash_height"]
    out: list[BandFlash] = []
    for f in range(1, n - 1):
        rise = rows[f] - rows[f - 1]
        on = (lit[f] & (rise >= cfg["flash_rise"])).tolist()
        for top in (True, False):
            run = on if top else on[::-1]
            k = next((i for i, v in enumerate(run) if not v), h)
            if not low <= k / h <= high:
                continue
            span = slice(0, k) if top else slice(h - k, h)
            rest = torch.ones(h, dtype=torch.bool)
            rest[span] = False
            if (rise[rest].abs() >= cfg["flash_rise"] / 2).float().mean() > cfg["band_flash_rest"]:
                continue  # the rest of the picture changed too: a cut or a full flash
            level = rows[:, span].mean(1)
            end = f + 1
            while end < n - 1 and level[end] - level[f - 1] >= cfg["flash_rise"]:
                end += 1
            if end - f > longest or any(b.start <= f < b.end for b in out):
                continue
            base = float(level[end])
            alpha = [
                round(min(1.0, (float(level[i]) - base) / (255 - base)), 2) for i in range(f, end)
            ]
            out.append(BandFlash(f, end, span.start / h, span.stop / h, alpha))
    return out


def add_band_flash_layers(
    template: dict[str, Any], grey: torch.Tensor, fps: int, cfg: dict[str, Any]
) -> None:
    """Band flashes as near-white shapes, skipping frames a full flash already lights."""
    lit = {
        f
        for la in template["layers"]
        if la["id"].startswith("flash_")
        for f in range(round(la["startMs"] * fps / 1000), round(la["endMs"] * fps / 1000))
    }
    for fl in band_flashes(grey, cfg, fps):
        if fl.start in lit:
            continue
        box = {"tMs": 0, "x": 0.0, "y": round(fl.y0, 4), "w": 1.0, "h": round(fl.y1 - fl.y0, 4)}
        keys = [
            {"tMs": ms(fl.start + k, fps) - ms(fl.start, fps), "v": max(0.0, a), "ease": "hold"}
            for k, a in enumerate(fl.opacity)
        ]
        side = "top" if fl.y0 == 0 else "low"
        template["layers"].append({
            "id": f"flash_{fl.start}_{side}", "type": "shape", "zIndex": 30,
            "startMs": ms(fl.start, fps), "endMs": ms(fl.end, fps),
            "geometry": {"keyframes": [box]},
            "fill": {"kind": "solid", "color": "#FFF7E8"},
            "tracks": {"opacity": keys},
        })  # fmt: skip
