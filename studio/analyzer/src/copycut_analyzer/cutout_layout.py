"""Layout footprints for separating independent panel switches from subject mattes, and the
layer JSON of the cut-outs found over them."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import torch

from .build import ms

if TYPE_CHECKING:
    from .cutouts import Cutout, Fade


@dataclass(frozen=True, slots=True)
class Region:
    """A footage layer on the proxy: pixel columns, normalized rows, and frame span."""

    slot_id: str
    start: int
    end: int
    x0: int
    x1: int
    z: int
    closed: frozenset[int]  # frames where its mask is not fully open (band animating)
    y0: float = 0.0
    y1: float = 1.0
    grid: tuple[int, int] | None = None
    shaped: bool = False

    def is_panel(self) -> bool:
        return self.y0 > 0 or self.y1 < 1

    def footprint(self, height: int, width: int) -> torch.Tensor:
        columns = _axis(width, self.x0, self.x1)
        rows = _axis(height, round(height * self.y0), round(height * self.y1))
        return rows[:, None] & columns[None, :]


def _axis(size: int, start: int, end: int) -> torch.Tensor:
    positions = torch.arange(size)
    return (positions >= start) & (positions < end)


def grid_cells(height: int, width: int, cols: int, rows: int) -> list[torch.Tensor]:
    columns = [_axis(width, round(c * width / cols), round((c + 1) * width / cols))
               for c in range(cols)]  # fmt: skip
    bands = [_axis(height, round(r * height / rows), round((r + 1) * height / rows))
             for r in range(rows)]  # fmt: skip
    return [band[:, None] & column[None, :] for band in bands for column in columns]


def frame_number(ms_value: int, fps: int) -> int:
    return (2 * ms_value * fps + 1000) // 2000


def _mask_open(layer: dict[str, Any], fps: int, tolerance: float) -> list[bool]:
    """Per frame of the layer: is its mask (if any) fully open, i.e. the geometry box?"""
    start, end = frame_number(layer["startMs"], fps), frame_number(layer["endMs"], fps)
    box = layer["geometry"]["keyframes"][0]
    if "mask" not in layer:
        return [True] * (end - start)
    keys = [(frame_number(k["tMs"], fps), k) for k in layer["mask"]["keyframes"]]
    out = []
    for f in range(end - start):
        t, k = max((tk for tk in keys if tk[0] <= f), key=lambda tk: tk[0], default=keys[0])
        nxt = next((tk for tk in keys if tk[0] > f), None)
        y, h = k["y"], k["h"]
        if nxt is not None and k.get("ease") != "hold" and f > t:
            a = (f - t) / (nxt[0] - t)
            y, h = y + a * (nxt[1]["y"] - y), h + a * (nxt[1]["h"] - h)
        out.append(abs(y - box["y"]) <= tolerance and abs(h - box["h"]) <= tolerance)
    return out


def regions_of(template: dict[str, Any], width: int, ref_height: int) -> list[Region]:
    """The template's footage layers on a proxy `width` columns wide."""
    fps = template["meta"]["fps"]
    layers = [
        la for la in template["layers"] if la["type"] == "video_region" and "cutout" not in la
    ]
    boxes = [la["geometry"]["keyframes"][0] for la in layers]
    top = min((b["y"] for b in boxes), default=0)
    bottom = max((b["y"] + b["h"] for b in boxes), default=1)
    out = []
    for la in layers:
        box = la["geometry"]["keyframes"][0]
        start, end = frame_number(la["startMs"], fps), frame_number(la["endMs"], fps)
        is_open = _mask_open(la, fps, 1 / ref_height)  # within one reference row
        clip = la.get("clip", {})
        grid = (clip.get("cols", 1), clip.get("rows", 1)) if clip.get("shape") == "tiles" else None
        out.append(
            Region(
                slot_id=la["slot"]["slotId"], start=start, end=end,
                x0=round(box["x"] * width), x1=round((box["x"] + box["w"]) * width),
                z=la.get("zIndex", 0),
                closed=frozenset(start + i for i, o in enumerate(is_open) if not o),
                y0=(box["y"] - top) / (bottom - top),
                y1=(box["y"] + box["h"] - top) / (bottom - top),
                grid=grid,
                shaped=bool(clip),
            )
        )  # fmt: skip
    return out


def cutout_layers(
    cutouts: list[Cutout], regions: list[Region], rect: dict[str, float], fps: int, first_slot: int
) -> list[dict[str, Any]]:
    """Layer JSON for each cut-out (and its white silhouette), numbered from `first_slot`."""
    layers: list[dict[str, Any]] = []

    def add(start: int, end: int, c: Cutout, flash: Fade | None) -> None:
        number = first_slot + len(layers)
        z = max(
            c.min_z, 1 + max((r.z for r in regions if r.start < end and start < r.end), default=0)
        )
        length = ms(end, fps) - ms(start, fps)
        keys: list[dict[str, Any]] = [{"tMs": 0, **rect, "ease": "hold"}]
        if flash is not None:
            hold = ms(flash.hold_end, fps) - ms(start, fps)
            keys = [{"tMs": 0, **rect, "opacity": 1, "ease": "linear"}]
            if 0 < hold < length:
                keys.append({"tMs": hold, **rect, "opacity": 1, "ease": "linear"})
            keys.append({"tMs": length, **rect, "opacity": 0, "ease": "linear"})
        slot_id = f"shot_{number:03d}"
        cutout: dict[str, Any] = {"subject": c.subject}
        if c.continues is not None:
            cutout["continues"] = c.continues
        layers.append(
            {
                "id": f"cutout_{number:03d}", "type": "video_region",
                "startMs": ms(start, fps), "endMs": ms(end, fps), "zIndex": z,
                "geometry": {"keyframes": keys, "fit": "cover"},
                "slot": {
                    "slotId": slot_id,
                    "signature": {
                        "refFrames": [f"emb:ref/{slot_id}_{p}" for p in ("start", "mid", "end")],
                        "minContinuousMs": length, "pose": None,
                    },
                    "source": None,
                },
                "effects": [], "cutout": cutout,
                **({"presets": [{"name": "silhouette_white", "fromMs": 0, "toMs": length}]}
                   if flash is not None else {}),
            }
        )  # fmt: skip

    for c in cutouts:
        add(c.start, c.end, c, None)
        if c.flash is not None and c.flash.zero > c.end:
            add(c.end, c.flash.zero, c, c.flash)
    return layers
