"""Editor operations on presets (ADR 0003): any edit, from the registry or the project's own
presets, applied to any layer as data. Re-expansion and validation happen in
`operations.apply_operation`."""

from __future__ import annotations

from typing import Any

from .presets import PresetError, preset_def

Doc = dict[str, Any]
Op = dict[str, Any]


def _need(op: Op, key: str, kind: type | tuple[type, ...]) -> Any:
    from .operations import _need as need  # one definition of the error message

    return need(op, key, kind)


def _err(code: str, message: str) -> Exception:
    from .operations import OperationError

    return OperationError(code, message)


def set_presets(doc: Doc, layer: Doc, uses: list[Doc]) -> None:
    """Replace the layer's preset list; tracks only presets wrote are dropped (re-expanded)."""
    gone = {p for u in layer.get("presets", []) for p in _written(doc, u)}
    kept = {k: v for k, v in (layer.get("tracks") or {}).items() if k not in gone}
    layer.pop("tracks", None)
    if kept:
        layer["tracks"] = kept
    layer.pop("presets", None)
    if uses:
        layer["presets"] = uses


def _written(doc: Doc, use: Doc) -> list[str]:
    """Properties a preset use writes (its definition: the project's own or the registry)."""
    try:
        return list(preset_def(doc, use["name"]).get("writes", {}))
    except PresetError:
        return []


def apply_preset(doc: Doc, op: Op) -> None:
    """{layerId, name, params?, fromMs?, toMs?} or {layerId, name, side: in|out, durationMs}:
    any preset (registry or the project's own) on any layer, over a window of it."""
    layer = next((la for la in doc["layers"] if la["id"] == _need(op, "layerId", str)), None)
    if layer is None:
        raise _err("UNKNOWN_LAYER", "no such layer")
    if doc.get("schemaVersion") == "1.0":
        raise _err("BAD_OPERATION", "presets need a 1.1 project (copycut_schema.migrate)")
    length = layer["endMs"] - layer["startMs"]
    if "side" in op:
        d = min(max(1, int(_need(op, "durationMs", int))), length)
        frm, to = (0, d) if op["side"] == "in" else (length - d, length)
    else:
        frm, to = int(op.get("fromMs", 0)), int(op.get("toMs", length))
    use: Doc = {"name": _need(op, "name", str), "fromMs": frm, "toMs": to}
    if op.get("params"):
        use["params"] = _need(op, "params", dict)
    set_presets(doc, layer, [*layer.get("presets", []), use])


def remove_preset(doc: Doc, op: Op) -> None:
    """{layerId, name}: every use of that preset on the layer goes."""
    layer = next((la for la in doc["layers"] if la["id"] == _need(op, "layerId", str)), None)
    if layer is None:
        raise _err("UNKNOWN_LAYER", "no such layer")
    name = _need(op, "name", str)
    uses = layer.get("presets", [])
    if not any(u["name"] == name for u in uses):
        raise _err("NOT_FOUND", "the layer has no such preset")
    set_presets(doc, layer, [u for u in uses if u["name"] != name])


def fit_presets(before: Doc, after: Doc) -> None:
    """An operation that changed a layer's length (snap_to_beat) stretches its preset windows
    like its keyframes: an entrance stays at the start, an exit stays at the end."""
    old = {la["id"]: la["endMs"] - la["startMs"] for la in before["layers"]}
    for la in after["layers"]:
        was, now = old.get(la["id"]), la["endMs"] - la["startMs"]
        if not la.get("presets") or was in (None, now):
            continue
        assert was is not None  # noqa: S101 - checked above
        la["presets"] = [
            {**u, "fromMs": round(u["fromMs"] * now / was), "toMs": round(u["toMs"] * now / was)}
            for u in la["presets"]
        ]


def move_layer_edges(layer: Doc, start_ms: int, end_ms: int) -> None:
    """Give `layer` new edges (project ms) and carry its preset windows along: an entrance (a
    window from 0) stays at the start, an exit (a window to the end) moves with the end, any
    other window keeps its time on screen; windows left outside the layer go."""
    old_len = layer["endMs"] - layer["startMs"]
    shift = layer["startMs"] - start_ms  # how much later, in layer time, the same moment falls
    new_len = end_ms - start_ms
    uses = []
    for u in layer.get("presets", []):
        if u["fromMs"] == 0:
            frm, to = 0, min(u["toMs"], new_len)
        elif u["toMs"] == old_len:
            frm, to = max(0, new_len - (u["toMs"] - u["fromMs"])), new_len
        else:
            frm, to = max(0, u["fromMs"] + shift), min(new_len, u["toMs"] + shift)
        if to > frm:
            uses.append({**u, "fromMs": frm, "toMs": to})
    layer["startMs"], layer["endMs"] = start_ms, end_ms
    if uses:
        layer["presets"] = uses
    else:
        layer.pop("presets", None)
