"""Editor operations (CLAUDE.md §5.3): the ONLY way a project changes after it is created.

The guided editor, text commands and the API all send the same small operations. Each one is a
plain dict `{"op": "<name>", ...}`. `apply_operation` is pure: it returns a new project and
never mutates its input, so callers keep the previous version for undo.

Every result is re-validated with `check_project`, so an operation can never produce a project
that breaks the continuity rule or any other invariant — it is rejected instead.

Implemented: edit_text, set_text_style, swap_source, slide_interval, set_crop, set_transition,
remove_slot, set_music.
Still to add from §5.3: snap_to_beat, set_color_strength, reorder_slots, add_clip,
use_template_section.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from typing import Any

from .validate import ProjectValidationError, check_project

Doc = dict[str, Any]
Op = dict[str, Any]

MAX_TEXT_LEN = 500  # same limit as the schema's TextLayer.text
_TRANSITION_SLOTS = {"in": "transitionIn", "out": "transitionOut"}
# Text style fields the editor may change (values are still checked by the schema).
_STYLE_FIELDS = frozenset({"fontFamily", "weight", "sizeRel", "color", "letterSpacing", "align"})
MAX_UPSCALE = 1.25  # CLAUDE.md §6: enlarging more than this needs a user-facing warning


class OperationError(ValueError):
    """The operation itself is malformed or cannot apply. `code` is safe to log."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


def _need(op: Op, key: str, kind: type | tuple[type, ...]) -> Any:
    value = op.get(key)
    # bool is an int in Python; never accept it where a number is expected
    if value is None or isinstance(value, bool) or not isinstance(value, kind):
        raise OperationError("BAD_OPERATION", f"'{key}' is missing or has the wrong type")
    return value


def _layer(doc: Doc, layer_id: str, layer_type: str) -> Doc:
    for layer in doc["layers"]:
        if layer["id"] == layer_id:
            if layer["type"] != layer_type:
                raise OperationError("WRONG_LAYER_TYPE", f"layer is not a {layer_type} layer")
            found: Doc = layer
            return found
    raise OperationError("UNKNOWN_LAYER", "no layer with that id")


def _linked_cutouts(doc: Doc, slot_id: str) -> list[Doc]:
    """Cut-out layers that show the same footage as `slot_id` (cutout.continues)."""
    return [la for la in doc["layers"] if la.get("cutout", {}).get("continues") == slot_id]


def _edit_text(doc: Doc, op: Op) -> None:
    layer = _layer(doc, _need(op, "layerId", str), "text")
    if not layer.get("editable", True):
        raise OperationError("NOT_EDITABLE", "this text layer is locked by the template")
    text = _need(op, "text", str)
    if len(text) > MAX_TEXT_LEN:
        raise OperationError("TEXT_TOO_LONG", f"text is longer than {MAX_TEXT_LEN} characters")
    layer["text"] = text


def _set_text_style(doc: Doc, op: Op) -> None:
    """Change some style fields of a text layer; the rest keep their values."""
    layer = _layer(doc, _need(op, "layerId", str), "text")
    if not layer.get("editable", True):
        raise OperationError("NOT_EDITABLE", "this text layer is locked by the template")
    style = _need(op, "style", dict)
    unknown = set(style) - _STYLE_FIELDS
    if unknown or not style:
        raise OperationError("BAD_OPERATION", "'style' has no or unknown fields")
    layer["style"] = {**layer["style"], **style}


def _set_crop(doc: Doc, op: Op) -> None:
    """Reframe: choose which part of the footage fills the slot (null = whole frame)."""
    layer = _layer(doc, _need(op, "layerId", str), "video_region")
    source = layer["slot"]["source"]
    if source is None:
        raise OperationError("SLOT_EMPTY", "slot has no footage to reframe")
    if "crop" not in op:
        raise OperationError("BAD_OPERATION", "'crop' is required (null shows the whole frame)")
    crop = op["crop"]
    if crop is None:
        source.pop("crop", None)
        return
    if not isinstance(crop, dict):
        raise OperationError("BAD_OPERATION", "'crop' must be an object or null")
    values: list[Any] = [crop.get(k) for k in ("x", "y", "w", "h")]
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in values):
        raise OperationError("OUT_OF_RANGE", "crop must be four numbers inside the frame")
    x, y, w, h = (float(v) for v in values)
    if x + w > 1.0001 or y + h > 1.0001:
        raise OperationError("OUT_OF_RANGE", "crop must stay inside the footage frame")
    source["crop"] = {"x": x, "y": y, "w": w, "h": h}


def _swap_source(doc: Doc, op: Op) -> None:
    """Fill or replace a slot: one asset, one continuous interval of exactly the slot's length."""
    layer = _layer(doc, _need(op, "layerId", str), "video_region")
    in_ms = _need(op, "inMs", int)
    if in_ms < 0:
        raise OperationError("BAD_OPERATION", "'inMs' must be >= 0")
    source: Doc = {
        "assetId": _need(op, "assetId", str),
        "inMs": in_ms,
        "outMs": in_ms + layer["endMs"] - layer["startMs"],
    }
    if "crop" in op:
        source["crop"] = _need(op, "crop", dict)
    layer["slot"]["source"] = source
    # Cut-outs of the old footage no longer belong to this slot: empty them so they can be
    # re-matted from the new footage instead of showing a subject from another clip.
    for cut in _linked_cutouts(doc, layer["slot"]["slotId"]):
        cut["slot"]["source"] = None


def _slide_interval(doc: Doc, op: Op) -> None:
    """Move in/out together inside the same asset (length and continuity unchanged)."""
    layer = _layer(doc, _need(op, "layerId", str), "video_region")
    delta = _need(op, "deltaMs", int)
    if layer["slot"]["source"] is None:
        raise OperationError("SLOT_EMPTY", "slot has no footage to slide")
    # linked cut-outs are the same footage at the same moment: they move with their slot
    for target in (layer, *_linked_cutouts(doc, layer["slot"]["slotId"])):
        source = target["slot"]["source"]
        if source is None:
            continue
        if source["inMs"] + delta < 0:
            raise OperationError("OUT_OF_RANGE", "interval would start before the clip begins")
        source["inMs"] += delta
        source["outMs"] += delta


def _set_transition(doc: Doc, op: Op) -> None:
    layer = _layer(doc, _need(op, "layerId", str), "video_region")
    side = op.get("side", "in")
    if side not in _TRANSITION_SLOTS:
        raise OperationError("BAD_OPERATION", "'side' must be 'in' or 'out'")
    layer[_TRANSITION_SLOTS[side]] = _need(op, "transition", dict)


def _remove_slot(doc: Doc, op: Op) -> None:
    layer = _layer(doc, _need(op, "layerId", str), "video_region")
    gone = [layer, *_linked_cutouts(doc, layer["slot"]["slotId"])]
    doc["layers"] = [la for la in doc["layers"] if not any(la is g for g in gone)]
    removed = {g["id"] for g in gone}
    doc["warnings"] = [w for w in doc.get("warnings", []) if w.get("layerId") not in removed]


def _set_music(doc: Doc, op: Op) -> None:
    if "assetId" not in op:
        raise OperationError("BAD_OPERATION", "'assetId' is required (null removes the music)")
    asset_id = op["assetId"]
    if asset_id is not None and not isinstance(asset_id, str):
        raise OperationError("BAD_OPERATION", "'assetId' must be a string or null")
    doc["music"] = {**(doc.get("music") or {}), "assetId": asset_id}


def upscale_factor(doc: Doc, layer: Doc) -> float | None:
    """How much the slot's footage is enlarged at its largest box (same maths as the renderer)."""
    source = layer.get("slot", {}).get("source")
    if source is None:
        return None
    asset = next((a for a in doc.get("assets", []) if a["id"] == source["assetId"]), None)
    if asset is None or not asset.get("width") or not asset.get("height"):
        return None
    crop = source.get("crop") or {"w": 1.0, "h": 1.0}
    frames = layer["geometry"]["keyframes"]
    sx = max(k["w"] for k in frames) * doc["meta"]["width"] / (crop["w"] * asset["width"])
    sy = max(k["h"] for k in frames) * doc["meta"]["height"] / (crop["h"] * asset["height"])
    contain = layer["geometry"].get("fit") == "contain"
    return float(min(sx, sy) if contain else max(sx, sy))


def refresh_upscale_warnings(doc: Doc) -> None:
    """Recompute UPSCALE warnings (CLAUDE.md §6: never enlarge > MAX_UPSCALE silently)."""
    warnings = [w for w in doc.get("warnings", []) if w.get("code") != "UPSCALE"]
    for layer in doc["layers"]:
        if layer["type"] != "video_region":
            continue
        factor = upscale_factor(doc, layer)
        if factor is not None and factor > MAX_UPSCALE:
            warnings.append(
                {
                    "code": "UPSCALE",
                    "layerId": layer["id"],
                    "message": f"This clip is enlarged {factor:.1f}x to fill its frame and may "
                    "look soft. Use a higher-resolution clip, or one shot in the same "
                    "orientation as the template, or zoom in less.",
                }
            )
    doc["warnings"] = warnings


_HANDLERS: dict[str, Callable[[Doc, Op], None]] = {
    "edit_text": _edit_text,
    "set_text_style": _set_text_style,
    "set_crop": _set_crop,
    "swap_source": _swap_source,
    "slide_interval": _slide_interval,
    "set_transition": _set_transition,
    "remove_slot": _remove_slot,
    "set_music": _set_music,
}

OPERATIONS = frozenset(_HANDLERS)


def apply_operation(doc: Doc, op: Op) -> Doc:
    """Return a new, validated project with `op` applied. Never mutates `doc`.

    Raises OperationError if the operation is malformed or cannot apply, and
    ProjectValidationError if the result would break a project invariant.
    """
    if doc.get("kind") != "project":
        raise OperationError("NOT_A_PROJECT", "operations apply to projects, not templates")
    name = op.get("op")
    handler = _HANDLERS.get(name) if isinstance(name, str) else None
    if handler is None:
        raise OperationError("UNKNOWN_OPERATION", "unknown operation")
    result = copy.deepcopy(doc)
    handler(result, op)
    # The canvas ratio comes from the reference; reflowing a template breaks its layout.
    if (result["meta"]["width"], result["meta"]["height"]) != (
        doc["meta"]["width"],
        doc["meta"]["height"],
    ):
        raise OperationError("CANVAS_LOCKED", "the output size is fixed by the template")
    refresh_upscale_warnings(result)
    issues = check_project(result)
    if issues:
        raise ProjectValidationError(issues)
    return result
