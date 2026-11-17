"""Editor operations (CLAUDE.md §5.3): the ONLY way a project changes after it is created.

The guided editor, text commands and the API all send the same small operations. Each one is a
plain dict `{"op": "<name>", ...}`. `apply_operation` is pure: it returns a new project and
never mutates its input, so callers keep the previous version for undo.

Every result is re-validated with `check_project`, so an operation can never produce a project
that breaks the continuity rule or any other invariant — it is rejected instead.

Implemented (all of §5.3): edit_text, set_text_style, swap_source, slide_interval, set_crop,
set_transition, remove_slot, set_music, snap_to_beat, reorder_slots, add_clip,
set_color_strength, use_template_section. Their exact meaning is in packages/schema/CLAUDE.md.
"""

from __future__ import annotations

import copy
import itertools
import math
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
# set_color_strength: the one look the renderer reproduces (services/renderer/src/lib/support.ts).
COLOR_LOOK = "cinematic"
ALL_LAYERS = "all"
_FULL_FRAME = {"keyframes": [{"tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1}], "fit": "cover"}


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


def _frame_ms(frame: int, fps: float) -> int:
    """Frame start in ms, round half up (same rule as the renderer and exporter)."""
    return math.floor(frame * 1000 / fps + 0.5)


def _ms_frame(ms: int, fps: float) -> int:
    return math.floor(ms * fps / 1000 + 0.5)


def _fit_source_to_slot(layer: Doc) -> None:
    """After a slot's length changed: the interval keeps its start and takes the new length.

    `minContinuousMs` describes how long the template's slot was; when the user shortens the
    slot on purpose it is capped to the new length, otherwise the slot could never be shortened.
    """
    length = layer["endMs"] - layer["startMs"]
    source = layer["slot"]["source"]
    if source is not None:
        source["outMs"] = source["inMs"] + length
    signature = layer["slot"].get("signature")
    if signature and signature.get("minContinuousMs", 0) > length:
        signature["minContinuousMs"] = length


def _relink_cutouts(doc: Doc, layer: Doc) -> None:
    """Point the slot's cut-outs at the moment of its (new) footage, or empty them.

    A cut-out may only show the same original footage at the same source-to-timeline offset as
    its slot (CUTOUT_CONTINUITY). If its matted asset comes from the slot's new footage and
    covers the needed interval, it is moved there; otherwise it is emptied to be re-matted.
    """
    assets = {a["id"]: a for a in doc.get("assets", [])}
    source = layer["slot"]["source"]
    for cut in _linked_cutouts(doc, layer["slot"]["slotId"]):
        cut_src = cut["slot"]["source"]
        if cut_src is None:
            continue
        cut_asset = assets.get(cut_src["assetId"], {})
        parent = cut_asset.get("derivedFrom") or {"assetId": cut_src["assetId"], "offsetMs": 0}
        length = cut["endMs"] - cut["startMs"]
        if source is not None and parent["assetId"] == source["assetId"]:
            moment = source["inMs"] + cut["startMs"] - layer["startMs"]
            in_ms: int = moment - parent.get("offsetMs", 0)
            if in_ms >= 0 and in_ms + length <= cut_asset.get("durationMs", in_ms + length):
                cut_src["inMs"] = in_ms
                cut_src["outMs"] = in_ms + length
                continue
        cut["slot"]["source"] = None


def _keyframes(layer: Doc) -> list[Doc]:
    """Every geometry and mask keyframe of a region."""
    return [*layer["geometry"]["keyframes"], *layer.get("mask", {}).get("keyframes", [])]


def _retime_keyframes(layer: Doc, old_len: int) -> None:
    """Stretch the layer's own box/mask animation to its new length (shape kept, not cut off)."""
    new_len = layer["endMs"] - layer["startMs"]
    for k in _keyframes(layer):
        k["tMs"] = round(k["tMs"] * new_len / old_len)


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


def _snap_to_beat(doc: Doc, op: Op) -> None:
    """Move the cut at the END of this clip to the nearest beat (rounded to a whole frame).

    The cut is shared with the next clip on the same track (a non-cut-out region with the same
    zIndex that starts exactly where this one ends). Both clips keep showing the same footage
    at every moment: this one's outMs and the next one's inMs move with the cut, so each source
    stays one continuous interval of its asset and linked cut-outs keep their offset.
    """
    layer = _layer(doc, _need(op, "layerId", str), "video_region")
    if "cutout" in layer:
        raise OperationError("WRONG_LAYER_TYPE", "cut-outs follow their clip; snap the clip")
    beats: list[int] = (doc.get("music") or {}).get("beatsMs", [])
    if not beats:
        raise OperationError("NO_BEATS", "the music has no beats to snap to")
    track = (layer.get("zIndex", 0), layer["endMs"])
    following = [
        la
        for la in doc["layers"]
        if la["type"] == "video_region"
        and "cutout" not in la
        and (la.get("zIndex", 0), la["startMs"]) == track
    ]
    if len(following) != 1:
        raise OperationError("NO_NEXT_CLIP", "no single clip follows this one on its track")
    nxt = following[0]
    fps = float(doc["meta"]["fps"])
    cut = layer["endMs"]
    beat = min(beats, key=lambda b: abs(b - cut))
    target = _frame_ms(_ms_frame(beat, fps), fps)
    if target == cut:
        raise OperationError("ALREADY_ON_BEAT", "this cut is already on a beat")
    at = _ms_frame(target, fps)
    if at <= _ms_frame(layer["startMs"], fps) or _ms_frame(nxt["endMs"], fps) <= at:
        raise OperationError("OUT_OF_RANGE", "the nearest beat would leave a clip under 1 frame")
    delta = target - cut
    old_lengths = (layer["endMs"] - layer["startMs"], nxt["endMs"] - nxt["startMs"])
    layer["endMs"] = target
    nxt["startMs"] = target
    nxt_src = nxt["slot"]["source"]
    if nxt_src is not None:
        if nxt_src["inMs"] + delta < 0:
            raise OperationError("OUT_OF_RANGE", "the next clip would start before its footage")
        nxt_src["inMs"] += delta
    for la, old_len in zip((layer, nxt), old_lengths, strict=True):
        _retime_keyframes(la, old_len)
        _fit_source_to_slot(la)
    if "endBeat" in layer:
        layer["endBeat"] = beats.index(beat)
    nxt["startBeat"] = beats.index(beat)


def _reorder_slots(doc: Doc, op: Op) -> None:
    """Change which footage goes where; the template's timing and layout stay fixed.

    `layerIds` lists clips in their new order: the footage of layerIds[k] moves to the k-th of
    those clips in timeline order. Each moved interval keeps its asset and start and takes the
    length of its new slot. Linked cut-outs stay with their slot and follow its new footage.
    """
    ids = _need(op, "layerIds", list)
    if len(ids) < 2 or len(set(ids)) != len(ids) or not all(isinstance(i, str) for i in ids):
        raise OperationError("BAD_OPERATION", "'layerIds' needs two or more different layer ids")
    layers = [_layer(doc, i, "video_region") for i in ids]
    if any("cutout" in la for la in layers):
        raise OperationError("WRONG_LAYER_TYPE", "cut-outs follow their clip; reorder the clips")
    slots = sorted(layers, key=lambda la: (la["startMs"], la["id"]))
    sources = [copy.deepcopy(la["slot"]["source"]) for la in layers]
    assets = {a["id"]: a for a in doc.get("assets", [])}
    for slot, source, origin in zip(slots, sources, layers, strict=True):
        if source is not None:
            source["outMs"] = source["inMs"] + slot["endMs"] - slot["startMs"]
            duration = assets.get(source["assetId"], {}).get("durationMs")
            if duration is not None and source["outMs"] > duration:
                raise OperationError(
                    "OUT_OF_RANGE",
                    f"the footage of {origin['id']} is too short for {slot['id']}",
                )
        slot["slot"]["source"] = source
    for slot in slots:
        _relink_cutouts(doc, slot)


def _add_clip(doc: Doc, op: Op) -> None:
    """Append one full-frame clip after the end of the video; the video gets longer."""
    asset_id = _need(op, "assetId", str)
    in_ms = _need(op, "inMs", int)
    out_ms = _need(op, "outMs", int)
    if in_ms < 0 or out_ms <= in_ms:
        raise OperationError("BAD_OPERATION", "need 0 <= inMs < outMs")
    asset = next((a for a in doc.get("assets", []) if a["id"] == asset_id), None)
    if asset is not None and asset.get("alpha", False):
        raise OperationError("ASSET_KIND", "cut-out elements cannot be added as a clip")
    fps = float(doc["meta"]["fps"])
    frames = _ms_frame(out_ms - in_ms, fps)
    if frames < 1:
        raise OperationError("OUT_OF_RANGE", "the clip must be at least one frame long")
    start = doc["meta"]["durationMs"]
    end = _frame_ms(_ms_frame(start, fps) + frames, fps)
    taken = {la["id"] for la in doc["layers"]} | {
        la["slot"]["slotId"] for la in doc["layers"] if la["type"] == "video_region"
    }
    new_id = next(f"added_{n:02d}" for n in itertools.count(1) if f"added_{n:02d}" not in taken)
    source = {"assetId": asset_id, "inMs": in_ms, "outMs": in_ms + end - start}
    doc["layers"].append(
        {"id": new_id, "type": "video_region", "startMs": start, "endMs": end, "zIndex": 0}
        | {"geometry": copy.deepcopy(_FULL_FRAME), "slot": {"slotId": new_id, "source": source}}
        | {"effects": [], "transitionIn": {"type": "cut"}}
    )
    doc["meta"]["durationMs"] = end


def _set_color_strength(doc: Doc, op: Op) -> None:
    """Apply the cinematic colour look at `strength` (0 removes it) to one clip or all clips.

    The look itself lives in the renderer (subtle contrast up, saturation slightly down, a touch
    of warmth; kept gentle to protect skin tones). A clip's cut-outs get the same grade, so the
    matted subject never looks different from the footage it was cut from.
    """
    target = _need(op, "layerId", str)
    strength = _need(op, "strength", (int, float))
    if not 0 <= strength <= 1:
        raise OperationError("OUT_OF_RANGE", "'strength' must be between 0 and 1")
    if target == ALL_LAYERS:
        layers = [la for la in doc["layers"] if la["type"] == "video_region"]
    else:
        layer = _layer(doc, target, "video_region")
        layers = [layer, *_linked_cutouts(doc, layer["slot"]["slotId"])]
    for la in layers:
        effects = [e for e in la.get("effects", []) if e["type"] != "color_grade"]
        if strength > 0:
            # graded before any other effect (e.g. a white silhouette flash stays white)
            grade = {"type": "color_grade", "params": {"look": COLOR_LOOK, "strength": strength}}
            effects.insert(0, grade)
        la["effects"] = effects


def _use_template_section(doc: Doc, op: Op) -> None:
    """Keep only one named music section of the template, as a shorter video.

    Sections run from their startMs to the next section (or the end). Layers overlapping the
    range are kept, the ones running past its end are trimmed. Only a section that starts at 0
    can be used: a later one would need the music to start part-way in, and schema 1.0 has no
    music offset field, so it is rejected instead of drifting out of sync.
    """
    name = _need(op, "section", str)
    sections = sorted((doc.get("music") or {}).get("sections", []), key=lambda s: s["startMs"])
    index = next((i for i, s in enumerate(sections) if s["name"] == name), None)
    if index is None:
        raise OperationError("UNKNOWN_SECTION", "the music has no section with that name")
    if sections[index]["startMs"] != 0:
        reason = "only the opening section can be used: music cannot start part-way in yet"
        raise OperationError("MUSIC_OFFSET_UNSUPPORTED", reason)
    end = min([s["startMs"] for s in sections[index + 1 : index + 2]] + [doc["meta"]["durationMs"]])
    if end <= 0:
        raise OperationError("OUT_OF_RANGE", "that section is empty")
    kept = [la for la in doc["layers"] if la["startMs"] < end]
    regions = {la["slot"]["slotId"] for la in kept if la["type"] == "video_region"}
    # a cut-out whose slot is gone would be left pointing at nothing: it goes with its slot
    kept = [la for la in kept if la.get("cutout", {}).get("continues", None) in (None, *regions)]
    for la in kept:
        if la["endMs"] <= end:
            continue
        la["endMs"] = end
        if la["type"] != "video_region":
            continue
        if any(k["tMs"] > end - la["startMs"] for k in _keyframes(la)):
            raise OperationError(
                "SECTION_SPLITS_ANIMATION",
                f"{la['id']} is animated across the end of the section and cannot be cut there",
            )
        _fit_source_to_slot(la)
    ids = {la["id"] for la in kept}
    doc["layers"] = kept
    doc["warnings"] = [w for w in doc.get("warnings", []) if w.get("layerId", None) in (None, *ids)]
    doc["meta"]["durationMs"] = end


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
    "snap_to_beat": _snap_to_beat,
    "reorder_slots": _reorder_slots,
    "add_clip": _add_clip,
    "set_color_strength": _set_color_strength,
    "use_template_section": _use_template_section,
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
