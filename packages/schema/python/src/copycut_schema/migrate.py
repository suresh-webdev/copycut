"""1.0 → 1.1: per-type transitions and effects become presets and blocks (ADR 0003).

Pure: returns a migrated copy, the input is untouched. The result renders like the original
(checked frame by frame on real footage); what changes is that every edit is now data a user
template could also carry.

| 1.0                                      | 1.1                                                  |
|------------------------------------------|------------------------------------------------------|
| transition `fade` / `dip_to_black`       | preset `fade_in` / `fade_out` over its duration      |
| transition `zoom` / `wipe` (never drawn) | `punch_in/out` / rect `clip` with its `dir` + reveal |
| effect `zoom_in`                         | `push_in` over the clip                              |
| transition `zoom_blur`                   | `zoom_blur_in` / `zoom_blur_out`                     |
| transition `glitch`                      | `slices {count 6, seed 0}` + `glitch`                |
| transition `shape_wipe` / `grid_reveal`  | `clip` star / ellipse / tiles + `reveal` / `conceal` |
| transition `flash`                       | a white `shape` layer over the clip: `flash_in/out`  |
| effect `invert {fromMs, toMs}`           | `negative` over that window                          |
| effect `grid_lines`                      | a `grid` shape layer over the clip                   |
| effect `color_grade` sepia / bw          | `sepia` / `black_and_white` with its strength        |
| effect `silhouette_white`                | `silhouette_white`                                   |

`color_grade` cinematic and auto looks, `color_correct`, text animations and geometry
keyframes are already data and stay. 1.0 effects that were never drawn and have no preset
(`zoom_out`, `blur`, `vignette`, `grain`) are dropped with an UNSUPPORTED_EFFECT warning.
1.1 has no transition fields: every one is removed (cuts need nothing).
"""

from __future__ import annotations

import copy
from typing import Any

from .presets import expand_presets

Doc = dict[str, Any]

_SHAPE_OF = {"star": "star", "circle": "ellipse"}


def _length(layer: Doc) -> int:
    return int(layer["endMs"] - layer["startMs"])


def _window(layer: Doc, t: Doc, side: str) -> tuple[int, int]:
    d = min(max(1, t.get("durationMs", 0)), _length(layer))
    return (0, d) if side == "in" else (_length(layer) - d, _length(layer))


def _migrate_region(layer: Doc, extra: list[Doc], dropped: list[str]) -> None:
    uses: list[Doc] = []
    for side, key in (("in", "transitionIn"), ("out", "transitionOut")):
        t = layer.pop(key, None)  # 1.1 has no transition fields
        if not t or t["type"] == "cut":
            continue
        frm, to = _window(layer, t, side)
        kind = t["type"]
        if kind in ("fade", "dip_to_black"):
            uses.append({"name": f"fade_{side}", "fromMs": frm, "toMs": to})
        elif kind == "zoom_blur":
            uses.append({"name": f"zoom_blur_{side}", "fromMs": frm, "toMs": to})
        elif kind == "glitch":
            layer["slices"] = {"count": 6, "seed": 0}
            # the glitch is strongest at the cut: entering it decays, leaving it builds up
            uses.append({"name": "glitch", "fromMs": frm, "toMs": to} if side == "in" else
                        {"name": "glitch_out", "fromMs": frm, "toMs": to})  # fmt: skip
        elif kind in ("shape_wipe", "grid_reveal"):
            if kind == "grid_reveal":
                layer["clip"] = {"shape": "tiles", "cols": t["cols"], "rows": t["rows"],
                                 "order": list(t["order"])}  # fmt: skip
            else:
                layer["clip"] = {"shape": _SHAPE_OF[t.get("shape", "circle")]}
            uses.append(
                {"name": "reveal" if side == "in" else "conceal", "fromMs": frm, "toMs": to}
            )
        elif kind == "zoom":  # never drawn in 1.0; a quick zoom is what it described
            uses.append({"name": f"punch_{side}", "fromMs": frm, "toMs": to})
        elif kind == "wipe":
            layer["clip"] = {"shape": "rect", "dir": t.get("dir", "left")}
            uses.append(
                {"name": "reveal" if side == "in" else "conceal", "fromMs": frm, "toMs": to}
            )
        elif kind == "flash":
            extra.append({
                "id": f"{layer['id']}_flash_{side}", "type": "shape",
                "startMs": layer["startMs"] + frm, "endMs": layer["startMs"] + to,
                "zIndex": layer.get("zIndex", 0), "geometry": copy.deepcopy(layer["geometry"]),
                "fill": {"kind": "solid", "color": "#FFFFFF"},
                "presets": [{"name": f"flash_{side}", "fromMs": 0, "toMs": to - frm}],
            })  # fmt: skip
    kept = []
    for e in layer.get("effects", []):
        p = e.get("params") or {}
        if e["type"] == "invert":
            frm, to = p.get("fromMs", 0), p.get("toMs", _length(layer))
            uses.append({"name": "negative", "fromMs": frm, "toMs": to})
        elif e["type"] == "silhouette_white":
            uses.append({"name": "silhouette_white", "fromMs": 0, "toMs": _length(layer)})
        elif e["type"] == "color_grade" and p.get("look") in ("sepia", "bw"):
            name = "sepia" if p["look"] == "sepia" else "black_and_white"
            uses.append({"name": name, "fromMs": 0, "toMs": _length(layer),
                         "params": {"strength": p["strength"]}})  # fmt: skip
        elif e["type"] == "grid_lines":
            extra.append({
                "id": f"{layer['id']}_grid", "type": "shape",
                "startMs": layer["startMs"], "endMs": layer["endMs"],
                "zIndex": layer.get("zIndex", 0), "geometry": copy.deepcopy(layer["geometry"]),
                "fill": {"kind": "grid", "color": p["color"], "cols": p["cols"],
                         "rows": p["rows"], "width": p["width"]},
            })  # fmt: skip
        elif e["type"] in ("color_correct", "color_grade"):
            kept.append(e)
        elif e["type"] == "zoom_in":
            uses.append({"name": "push_in", "fromMs": 0, "toMs": _length(layer)})
        else:  # never drawn in 1.0 (zoom_out, blur, vignette, grain): said so, not faked
            dropped.append(e["type"])
    layer["effects"] = kept
    if uses:
        layer["presets"] = [*layer.get("presets", []), *uses]
    # 1.0 drew grid lines inside the clip's box, so they faded with the clip: keep that
    fades = [u for u in uses if u["name"] in ("fade_in", "fade_out")]
    for shape in extra:
        if shape["fill"]["kind"] == "grid" and fades:
            shape["presets"] = [dict(u) for u in fades]


def migrate(doc: Doc) -> Doc:
    """A 1.1 copy of a 1.0 project or template (a 1.1 document is returned as a copy)."""
    out = copy.deepcopy(doc)
    if out.get("schemaVersion") != "1.0":
        return out
    layers: list[Doc] = []
    for layer in out["layers"]:
        extra: list[Doc] = []
        dropped: list[str] = []
        if layer["type"] == "video_region":
            _migrate_region(layer, extra, dropped)
        for kind in dropped:
            out.setdefault("warnings", []).append({
                "code": "UNSUPPORTED_EFFECT", "layerId": layer["id"],
                "message": f"1.0 effect {kind} was never rendered and has no preset yet: dropped.",
            })  # fmt: skip
        # drawn right above their clip: same zIndex, later in the list
        layers.extend([layer, *extra])
    out["layers"] = layers
    out["schemaVersion"] = "1.1"
    expand_presets(out)
    return out
