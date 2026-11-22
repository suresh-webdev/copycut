"""use_template_section (CLAUDE.md §5.3): cut a template down to one section of its music."""

from __future__ import annotations

from typing import Any

from .operations import Doc, Op, OperationError, _fit_source_to_slot, _keyframes, _need
from .presets import preset_tracks
from .stabilization import retime_stabilization


def _split(layer: Doc, edge: str) -> OperationError:
    reason = f"{layer['id']} is animated across the {edge} of the section; it cannot be cut there"
    return OperationError("SECTION_SPLITS_ANIMATION", reason)


def _constant(doc: Doc, use: Doc) -> bool:
    """A preset whose values do not change over its window (a look held over the clip): cutting
    its window keeps what it shows."""
    return all(len({k["v"] for k in keys}) == 1 for keys in preset_tracks(doc, use).values())


def _trim_blocks_head(doc: Doc, layer: Doc, cut: int) -> None:
    """ADR 0003 blocks of a layer starting `cut` ms later: preset windows and hand-written
    tracks move with it; one animating across the cut is refused like any animation."""
    uses = []
    for u in layer.get("presets", []):
        if u["toMs"] <= cut:
            continue  # it already played before the cut
        if u["fromMs"] < cut and not _constant(doc, u):
            raise _split(layer, "start")
        uses.append({**u, "fromMs": max(0, u["fromMs"] - cut), "toMs": u["toMs"] - cut})
    preset_props = {p for u in layer.get("presets", []) for p in preset_tracks(doc, u)}
    tracks = {}
    for prop, keys in (layer.get("tracks") or {}).items():
        if prop in preset_props:
            continue  # re-expanded from the moved windows
        before = [k for k in keys if k["tMs"] <= cut]
        after = [k for k in keys if k["tMs"] > cut]
        last = before[-1] if before else None
        if (
            last
            and after
            and last["tMs"] < cut
            and last.get("ease") != "hold"
            and last["v"] != after[0]["v"]
        ):
            raise _split(layer, "start")
        tracks[prop] = ([{**last, "tMs": 0}] if last else []) + [
            {**k, "tMs": k["tMs"] - cut} for k in after
        ]
    _replace_blocks(layer, uses, tracks)


def _trim_blocks_tail(doc: Doc, layer: Doc, length: int) -> None:
    """Blocks of a layer cut to `length`: windows that only start later never showed."""
    uses = []
    for u in layer.get("presets", []):
        if u["fromMs"] >= length:
            continue
        if u["toMs"] > length and not _constant(doc, u):
            raise _split(layer, "end")
        uses.append({**u, "toMs": min(u["toMs"], length)})
    preset_props = {p for u in layer.get("presets", []) for p in preset_tracks(doc, u)}
    tracks = {}
    for prop, keys in (layer.get("tracks") or {}).items():
        if prop in preset_props:
            continue
        if any(k["tMs"] > length for k in keys):
            raise _split(layer, "end")
        tracks[prop] = keys
    _replace_blocks(layer, uses, tracks)


def _replace_blocks(layer: Doc, uses: list[Doc], tracks: dict[str, Any]) -> None:
    layer.pop("presets", None)
    layer.pop("tracks", None)
    if uses:
        layer["presets"] = uses
    if tracks:
        layer["tracks"] = tracks


def _trim_head(layer: Doc, start: int) -> None:
    """Start `layer` at `start` (inside it) without changing what it shows from there on.

    Only exact: refused if anything animates across the cut (box, mask, fade-in, text in)."""
    cut = start - layer["startMs"]
    split = _split(layer, "start")
    if layer["type"] == "text":
        anim = layer.get("animation") or {}
        if anim.get("in", "none") != "none":
            if cut < anim.get("durationMs", 400):  # the renderer's default text animation
                raise split
            layer["animation"] = {**anim, "in": "none"}  # it already played before the cut
    else:
        for holder in (layer.get("geometry"), layer.get("mask")):
            if holder is None:
                continue
            before = [k for k in holder["keyframes"] if k["tMs"] <= cut]
            after = [k for k in holder["keyframes"] if k["tMs"] > cut]
            last = before[-1] if before else None
            if last is not None and after and last["tMs"] < cut and last.get("ease") != "hold":
                fields = ("x", "y", "w", "h", "opacity")
                if any(last.get(f, 1) != after[0].get(f, 1) for f in fields):
                    raise split
            head = [{**last, "tMs": 0}] if last is not None else []
            holder["keyframes"] = head + [{**k, "tMs": k["tMs"] - cut} for k in after]
        if (layer.get("slot") or {}).get("source") is not None:
            layer["slot"]["source"]["inMs"] += cut
    layer["startMs"] = start


def _trim_tail(layer: Doc, end: int) -> None:
    """End `layer` at `end` (inside it) without changing what it shows up to there.

    The renderer anchors a text's `out` animation to the layer's END, so a kept exit would play
    earlier than in the original. An exit that starts after the cut never showed: it is
    dropped. One already running at the cut is refused, like box/mask animation. (Preset
    windows: `_trim_blocks_tail`.)
    """
    cut = layer["endMs"] - end  # how much is taken off the end
    if layer["type"] == "text":
        anim = layer.get("animation") or {}
        if anim.get("out", "none") != "none":
            if cut < anim.get("durationMs", 400):  # the renderer's default text animation
                raise _split(layer, "end")
            layer["animation"] = {**anim, "out": "none"}
    else:
        if any(k["tMs"] > end - layer["startMs"] for k in _keyframes(layer)):
            raise _split(layer, "end")
    layer["endMs"] = end


def use_template_section(doc: Doc, op: Op) -> None:
    """Keep only one named music section of the template, as a shorter video.

    Sections run from their startMs to the next section (or the end). Layers overlapping the
    range are kept, trimmed exactly at both ends (refused if an animation crosses a cut), and
    moved to start at 0. The music follows: `music.offsetMs` advances by the section start, and
    beats, beat indices and sections are moved into the new timeline.
    """
    name = _need(op, "section", str)
    music = doc.get("music") or {}
    sections = sorted(music.get("sections", []), key=lambda s: s["startMs"])
    index = next((i for i, s in enumerate(sections) if s["name"] == name), None)
    if index is None:
        raise OperationError("UNKNOWN_SECTION", "the music has no section with that name")
    start = sections[index]["startMs"]
    end = min([s["startMs"] for s in sections[index + 1 : index + 2]] + [doc["meta"]["durationMs"]])
    if end <= start:
        raise OperationError("OUT_OF_RANGE", "that section is empty")
    kept = [la for la in doc["layers"] if la["startMs"] < end and la["endMs"] > start]
    regions = {la["slot"]["slotId"] for la in kept if la["type"] == "video_region"}
    # a cut-out whose slot is gone would be left pointing at nothing: it goes with its slot
    kept = [la for la in kept if la.get("cutout", {}).get("continues", None) in (None, *regions)]
    beats = music.get("beatsMs", [])
    new_index = {i: n for n, i in enumerate(i for i, b in enumerate(beats) if start <= b < end)}
    for la in kept:
        old_start, old_end = la["startMs"], la["endMs"]
        if "timeMap" in la and (old_start < start or old_end > end):
            raise _split(la, "start" if old_start < start else "end")
        if la["startMs"] < start:
            _trim_blocks_head(doc, la, start - la["startMs"])
            _trim_head(la, start)
        if la["endMs"] > end:
            _trim_blocks_tail(doc, la, end - la["startMs"])
            _trim_tail(la, end)
        if la["type"] == "video_region":
            if source := la["slot"]["source"]:
                retime_stabilization(
                    source, la["startMs"] - old_start, la["endMs"] - old_start, old_end - old_start
                )
            _fit_source_to_slot(la)
        la["startMs"] -= start
        la["endMs"] -= start
        for key in ("startBeat", "endBeat"):
            if key in la:
                if la[key] in new_index:
                    la[key] = new_index[la[key]]
                else:
                    del la[key]
    ids = {la["id"] for la in kept}
    doc["layers"] = kept
    doc["warnings"] = [w for w in doc.get("warnings", []) if w.get("layerId", None) in (None, *ids)]
    doc["meta"]["durationMs"] = end - start
    if doc.get("music"):
        music["offsetMs"] = music.get("offsetMs", 0) + start
        music["beatsMs"] = [b - start for b in beats if start <= b < end]
        music["sections"] = [{"name": name, "startMs": 0}]
