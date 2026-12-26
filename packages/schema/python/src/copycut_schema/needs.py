"""What footage a slot needs for its edits (ADR 0004), derived from the edits themselves so it
never drifts from them, plus whatever `signature.needs` adds by hand or from the analyzer.

- A cut-out that continues this slot needs a separable subject of the cut-out's kind.
- Text drawn above the slot while it is on screen should not cover the subject: its box (inside
  the slot's box) is a `keepClear` area. Text layers store a centre and a font size, not a box,
  so the box is an estimate from the characters (`TEXT_ADVANCE`) with a margin (`TEXT_MARGIN`).

Pure: no I/O. Used by the matcher, and by the editor to say why a clip was picked.
"""

from __future__ import annotations

from typing import Any

Doc = dict[str, Any]

TEXT_ADVANCE = 0.6  # average glyph advance / font size (caps-heavy Reel titles run 0.55-0.7)
TEXT_LINE = 1.2  # line height / font size
TEXT_MARGIN = 0.02  # added around the estimated box, relative to the frame
_CUTOUT_KIND = {"person": "person", "people": "people", "object": "object", "foreground": "any"}


def _box_at_start(layer: Doc) -> tuple[float, float, float, float]:
    k = layer["geometry"]["keyframes"][0]
    return k["x"], k["y"], k["w"], k["h"]


def text_box(text: Doc, width: int, height: int) -> tuple[float, float, float, float]:
    """Estimated (x, y, w, h) of a text layer, relative to the frame, margin included. A pinned
    text is where its corners put it (all its keys together)."""
    if "pin" in text:
        points = [c for k in text["pin"]["keyframes"] for c in k["corners"]]
        px0, py0 = min(p[0] for p in points), min(p[1] for p in points)
        px1, py1 = max(p[0] for p in points), max(p[1] for p in points)
        x0, y0 = max(0.0, px0 - TEXT_MARGIN), max(0.0, py0 - TEXT_MARGIN)
        x1, y1 = min(1.0, px1 + TEXT_MARGIN), min(1.0, py1 + TEXT_MARGIN)
        return x0, y0, x1 - x0, y1 - y0
    style = text.get("style", {})
    size = style.get("sizeRel", 0.05) * height  # px
    lines = str(text.get("text", "")).split("\n") or [""]
    chars = max(len(line) for line in lines)
    w = chars * size * (TEXT_ADVANCE + style.get("letterSpacing", 0.0)) / width
    h = len(lines) * size * TEXT_LINE * style.get("scaleY", 1.0) / height
    cx, cy = text["position"]["x"], text["position"]["y"]
    x0, y0 = max(0.0, cx - w / 2 - TEXT_MARGIN), max(0.0, cy - h / 2 - TEXT_MARGIN)
    x1, y1 = min(1.0, cx + w / 2 + TEXT_MARGIN), min(1.0, cy + h / 2 + TEXT_MARGIN)
    return x0, y0, x1 - x0, y1 - y0


def _above(doc: Doc, upper: Doc, lower: Doc) -> bool:
    """Paint order as the renderer: zIndex, then position in `layers`."""
    order = {la["id"]: i for i, la in enumerate(doc["layers"])}
    zu, zl = upper.get("zIndex", 0), lower.get("zIndex", 0)
    return zu > zl or (zu == zl and order[upper["id"]] > order[lower["id"]])


def slot_needs(doc: Doc, layer: Doc) -> Doc:
    """The needs of a `video_region` slot: `signature.needs` merged with what its edits imply
    (`{"subject": {...}, "keepClear": [...]}`; keys only when there is a need)."""
    sig = layer["slot"].get("signature", {})
    own = sig.get("needs", {})
    out: Doc = {}
    slot_id = layer["slot"]["slotId"]
    cut = next(
        (la for la in doc["layers"] if la["type"] == "video_region"
         and la.get("cutout", {}).get("continues") == slot_id),
        None,
    )  # fmt: skip
    if "subject" in own:
        out["subject"] = dict(own["subject"])
    elif cut is not None:
        out["subject"] = {"kind": _CUTOUT_KIND[cut["cutout"]["subject"]]}
    if cut is not None:
        out["subject"]["separable"] = True

    w, h = doc["meta"]["width"], doc["meta"]["height"]
    bx, by, bw, bh = _box_at_start(layer)
    clear = [dict(c) for c in own.get("keepClear", [])]
    for text in doc["layers"]:
        if text["type"] != "text" or not _above(doc, text, layer):
            continue
        if text["endMs"] <= layer["startMs"] or layer["endMs"] <= text["startMs"]:
            continue
        tx, ty, tw, th = text_box(text, w, h)
        x0, y0 = max(tx, bx), max(ty, by)
        x1, y1 = min(tx + tw, bx + bw), min(ty + th, by + bh)
        if x1 > x0 and y1 > y0 and bw > 0 and bh > 0:  # inside the slot's box, in its units
            rel = ((x0 - bx) / bw, (y0 - by) / bh, (x1 - x0) / bw, (y1 - y0) / bh)
            clear.append({k: round(v, 4) for k, v in zip("xywh", rel, strict=True)})
    if clear:
        out["keepClear"] = clear
    return out
