"""Presets: named edits as data (ADR 0003).

A preset writes keyframe tracks over a window of a layer. Its values are numbers or small
expressions over its parameters (`"1 + 0.25*{strength}"`): numbers, parameters, + - * /,
unary minus, parentheses, min() and max(). Nothing else parses, so presets from a user's
template are as safe as numbers.

`expand_presets(doc)` rewrites every layer's preset-driven tracks from its `presets` list (in
place). A property is either preset-driven (some preset on the layer writes it: its track is
regenerated) or hand-written (kept as it is). The renderer reads tracks only.

The registry is `copycut_schema/presets/*.json` (one preset per file, named after it); a
template's own `presets` map overrides it.
"""

from __future__ import annotations

import ast
import json
import operator
from collections.abc import Callable
from functools import cache
from importlib import resources
from itertools import pairwise
from typing import Any

Doc = dict[str, Any]

# Neutral value of every track property: where a property has no say, this holds.
NEUTRAL: dict[str, float] = {
    "x": 0.0, "y": 0.0, "scale": 1.0, "rotate": 0.0, "anchorX": 0.5, "anchorY": 0.5,
    "opacity": 1.0, "blur": 0.0, "brightness": 1.0, "contrast": 1.0, "saturate": 1.0,
    "hue": 0.0, "invert": 0.0, "sepia": 0.0, "grayscale": 0.0, "clipProgress": 1.0,
    "sliceAmount": 0.0, "motionSmear": 0.0, "radialSmear": 0.0,
    "smearAngle": 0.0, "edgeStreak": 0.0,
}  # fmt: skip

# Allowed values per property (the schema keeps types; ranges are checked here).
RANGE: dict[str, tuple[float, float]] = {
    "x": (-2, 2), "y": (-2, 2), "scale": (0, 20), "rotate": (-3600, 3600), "anchorX": (0, 1),
    "anchorY": (0, 1), "opacity": (0, 1), "blur": (0, 200), "brightness": (0, 10),
    "contrast": (0, 10), "saturate": (0, 10), "hue": (-360, 360), "invert": (0, 1),
    "sepia": (0, 1), "grayscale": (0, 1), "clipProgress": (0, 1), "sliceAmount": (0, 1),
    "motionSmear": (0, 300), "radialSmear": (0, 1),
    "smearAngle": (-360, 360), "edgeStreak": (0, 160),
}  # fmt: skip


class PresetError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


_BIN: dict[type, Callable[[float, float], float]] = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}  # fmt: skip
_CALLS: dict[str, Callable[..., float]] = {"min": min, "max": max}


def evaluate(expr: str | float, params: dict[str, float]) -> float:
    """Pure: the value of a preset expression. Raises PresetError on anything but numbers,
    {params}, + - * /, unary minus, parentheses, min() and max()."""
    if isinstance(expr, (int, float)) and not isinstance(expr, bool):
        return float(expr)
    if not isinstance(expr, str) or len(expr) > 200:
        raise PresetError("PRESET_EXPRESSION", "a value must be a number or a short expression")
    names = {f"{{{k}}}": f"p_{k}" for k in params}
    src = expr
    for placeholder, name in names.items():
        src = src.replace(placeholder, name)
    try:
        tree = ast.parse(src, mode="eval")
    except SyntaxError as e:
        raise PresetError("PRESET_EXPRESSION", f"cannot read {expr!r}") from e
    values = {f"p_{k}": float(v) for k, v in params.items()}

    def walk(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, (int, float))
            and not isinstance(node.value, bool)
        ):
            return float(node.value)
        if isinstance(node, ast.Name) and node.id in values:
            return values[node.id]
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN:
            right = walk(node.right)
            if isinstance(node.op, ast.Div) and right == 0:
                raise PresetError("PRESET_EXPRESSION", f"division by zero in {expr!r}")
            return _BIN[type(node.op)](walk(node.left), right)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -walk(node.operand)
        if (
            isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id in _CALLS and node.args and not node.keywords
        ):  # fmt: skip
            return float(_CALLS[node.func.id](*(walk(a) for a in node.args)))
        raise PresetError("PRESET_EXPRESSION", f"not allowed in {expr!r}")

    return walk(tree)


@cache
def registry() -> dict[str, Doc]:
    """The built-in presets, by name."""
    out: dict[str, Doc] = {}
    for entry in resources.files("copycut_schema").joinpath("presets").iterdir():
        if entry.name.endswith(".json"):
            out[entry.name[: -len(".json")]] = json.loads(entry.read_text("utf-8"))
    return out


def preset_def(doc: Doc, name: str) -> Doc:
    found = (doc.get("presets") or {}).get(name) or registry().get(name)
    if found is None:
        raise PresetError("UNKNOWN_PRESET", f"no preset named {name}")
    return found


def preset_params(definition: Doc, given: dict[str, float]) -> dict[str, float]:
    """Defaults overridden by `given`; unknown names and out-of-range values are refused."""
    spec: dict[str, Doc] = definition.get("params") or {}
    unknown = set(given) - set(spec)
    if unknown:
        raise PresetError("PRESET_PARAMS", f"unknown parameters {sorted(unknown)}")
    out: dict[str, float] = {}
    for name, s in spec.items():
        v = float(given[name]) if name in given else float(s["default"])
        if v < s.get("min", float("-inf")) or v > s.get("max", float("inf")):
            raise PresetError("PRESET_PARAMS", f"{name} is outside its range")
        out[name] = v
    return out


def preset_tracks(doc: Doc, use: Doc) -> dict[str, list[Doc]]:
    """Pure: the keys one preset use writes, in layer time (ms from the layer start)."""
    definition = preset_def(doc, use["name"])
    params = preset_params(definition, use.get("params") or {})
    frm, to = use["fromMs"], use["toMs"]
    out: dict[str, list[Doc]] = {}
    for prop, keys in definition["writes"].items():
        written = []
        for k in keys:
            v = evaluate(k["v"], params)
            lo, hi = RANGE[prop]
            if not lo <= v <= hi:
                raise PresetError("PRESET_PARAMS", f"{use['name']} writes {prop}={v} out of range")
            key: Doc = {"tMs": round(frm + k["t"] * (to - frm)), "v": round(v, 6)}
            if "ease" in k:
                key["ease"] = k["ease"]
            written.append(key)
        out[prop] = written
    return out


def expand_layer(doc: Doc, layer: Doc) -> None:
    """Regenerate the layer's preset-driven tracks (in place; see the module docstring).

    Windows of one property never overlap (PRESET_OVERLAP). Before the first window the
    property is neutral; between windows it holds what the earlier window ended on (a preset
    that must return to neutral writes that itself)."""
    uses = layer.get("presets") or []
    if not uses:
        return
    per_prop: dict[str, list[tuple[int, int, list[Doc]]]] = {}
    for use in uses:
        if not 0 <= use["fromMs"] < use["toMs"] <= layer["endMs"] - layer["startMs"]:
            raise PresetError("PRESET_WINDOW", f"{use['name']} must lie inside the layer")
        for prop, keys in preset_tracks(doc, use).items():
            per_prop.setdefault(prop, []).append((use["fromMs"], use["toMs"], keys))
    tracks = layer.setdefault("tracks", {})
    for prop, windows in per_prop.items():
        windows.sort(key=lambda w: w[0])
        track: list[Doc] = []
        for n, (frm, _to, keys) in enumerate(windows):
            if n and frm < windows[n - 1][1]:
                raise PresetError("PRESET_OVERLAP", f"two presets write {prop} at the same time")
            if not track and frm > 0:
                track.append({"tMs": 0, "v": NEUTRAL[prop], "ease": "hold"})
            if track:
                track[-1] = {**track[-1], "ease": "hold"}  # hold until this window starts
            for k in keys:
                if track and k["tMs"] <= track[-1]["tMs"]:
                    if k["tMs"] == track[-1]["tMs"]:
                        track[-1] = k  # the window's own key wins at a shared instant
                        continue
                    raise PresetError("PRESET_EXPRESSION", f"{prop} keys must move forward")
                track.append(k)
        tracks[prop] = track


def expand_presets(doc: Doc) -> None:
    """Regenerate preset-driven tracks on every layer (in place)."""
    for layer in doc.get("layers", []):
        expand_layer(doc, layer)


def _convex(corners: list[list[float]]) -> bool:
    """The corners turn the same way all round (top-left, top-right, bottom-right, bottom-left)
    and enclose an area: a pin that folds over itself has no picture to draw."""
    turns = []
    for i in range(4):
        (ax, ay), (bx, by), (cx, cy) = corners[i], corners[(i + 1) % 4], corners[(i + 2) % 4]
        turns.append((bx - ax) * (cy - by) - (by - ay) * (cx - bx))
    return all(t > 1e-9 for t in turns)


def check_blocks(doc: Doc, layer: Doc, lp: str, layer_ids: set[str]) -> list[tuple[str, str, str]]:
    """Pure: (code, path, message) for every block rule the schema cannot express."""
    issues: list[tuple[str, str, str]] = []
    length = layer["endMs"] - layer["startMs"]
    tracks: dict[str, list[Doc]] = layer.get("tracks") or {}
    for prop, keys in tracks.items():
        tp = f"{lp}/tracks/{prop}"
        times = [k["tMs"] for k in keys]
        if any(b <= a for a, b in pairwise(times)) or (times and times[-1] > length):
            issues.append(("TRACK_ORDER", tp, "keys must move forward and stay inside the layer"))
        lo, hi = RANGE[prop]
        if any(not lo <= k["v"] <= hi for k in keys):
            issues.append(("TRACK_RANGE", tp, f"{prop} must stay within {lo}..{hi}"))
    if "clipProgress" in tracks and "clip" not in layer:
        issues.append(
            ("BLOCK_MISSING", f"{lp}/tracks/clipProgress", "a clipProgress track needs a clip")
        )
    if "sliceAmount" in tracks and "slices" not in layer:
        issues.append(
            ("BLOCK_MISSING", f"{lp}/tracks/sliceAmount", "a sliceAmount track needs slices")
        )
    clip = layer.get("clip")
    if clip and clip["shape"] == "tiles":
        cols, rows = clip.get("cols"), clip.get("rows")
        if (
            cols is None
            or rows is None
            or sorted(clip.get("order", [])) != list(range(cols * rows))
        ):
            issues.append(("CLIP_PARAMS", f"{lp}/clip", "tiles: order shows every tile once"))
    if (
        clip
        and clip["shape"] in ("polygon", "path")
        and not clip.get("points" if clip["shape"] == "polygon" else "path")
    ):
        issues.append(("CLIP_PARAMS", f"{lp}/clip", f"{clip['shape']} needs its points or path"))
    pin = layer.get("pin")
    if pin:
        times = [k["tMs"] for k in pin["keyframes"]]
        if any(b <= a for a, b in pairwise(times)) or times[-1] > length:
            issues.append(
                ("TRACK_ORDER", f"{lp}/pin", "keys must move forward and stay inside the layer")
            )
        if not all(_convex(k["corners"]) for k in pin["keyframes"]):
            issues.append(
                ("PIN_SHAPE", f"{lp}/pin", "the four corners make a convex quadrilateral")
            )
    matte = layer.get("matte")
    if matte and (matte["layerId"] not in layer_ids or matte["layerId"] == layer["id"]):
        issues.append(("UNKNOWN_LAYER", f"{lp}/matte/layerId", "a matte names another layer"))
    if layer.get("presets"):
        try:
            expected = {**layer, "tracks": dict(tracks)}
            expand_layer(doc, expected)
        except PresetError as e:
            issues.append((e.code, f"{lp}/presets", str(e)))
        else:
            if expected["tracks"] != tracks:
                issues.append(
                    (
                        "PRESET_STALE",
                        f"{lp}/tracks",
                        "tracks differ from their presets: run expand_presets",
                    )
                )
    return issues
