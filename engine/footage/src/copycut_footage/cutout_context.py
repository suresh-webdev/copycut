"""Use grounded footage descriptions to assess linked foregrounds and setting."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from copycut_schema.needs import TEXT_MARGIN, text_box

from .candidates import Shot, Window
from .describe import Box, Description
from .fit import Labels, in_window, subjects_of, to_slot
from .matte import cut_off, open_edges

if TYPE_CHECKING:
    from .assign import Candidate, SlotSpec

_PLACE_PATTERNS = {
    "raised": (
        r"\b(?:on|from|at) (?:the )?(?:top of (?:a|the) (?:building|skyscraper|tower)"
        r"|(?:an? )?(?:rooftop|observation deck))\b"
    ),
    "trail": (
        r"\b(?:walking|hiking|running|standing) (?:down|along|on|through) "
        r"(?:a |the )?(?:(?:forest|bamboo|wooded) )?(?:path|trail)\b"
    ),
    "street": r"\b(?:on|down|along|across) (?:a |the )?(?:street|crosswalk|sidewalk|pavement)\b",
    "river": r"\b(?:view of|bridge (?:over|across)) (?:a |the )?(?:river|waterfall|ocean|sea)\b",
    "landscape": r"\b(?:mountains|hills|valley|foothills)\b",
}
_PLACE_CLASHES = {
    frozenset(pair) for pair in (("raised", "street"), ("raised", "landscape"), ("trail", "river"))
}


def _scene_place(samples: list[Description], start: int, end: int) -> str | None:
    captions = [d.caption.lower() for d in in_window(samples, start, end)
                if start - 800 <= d.t_ms <= end + 800]  # fmt: skip
    places = {next((place for place, words in _PLACE_PATTERNS.items() if re.search(words, c)), None)
              for c in captions}  # fmt: skip
    return next(iter(places)) if len(places) == 1 else None


def invisible_region(layer: dict[str, Any]) -> bool:
    """A source-only region has zero opacity for its entire timeline."""
    opacity = layer.get("tracks", {}).get("opacity", [])
    geometry = layer.get("geometry", {}).get("keyframes", [])
    return bool(opacity and all(key["v"] == 0 for key in opacity)) or bool(
        geometry and all(key.get("opacity", 1) == 0 for key in geometry)
    )


def context_pair(
    layers: list[dict[str, Any]], child: dict[str, Any], anchor: dict[str, Any]
) -> dict[str, Any] | None:
    """The plate a realistic cut-out `child` of `anchor`'s footage is set over (another shot in
    the same box, fully open), whose setting must suit the subject's; None when the pairing
    cannot clash (layered with its own shot, a silhouette or negative, a masked plate...).
    From the template alone, so the matcher and the planner see the same pairs."""
    a, b = child["startMs"], child["endMs"]
    if anchor["startMs"] < b and a < anchor["endMs"]:
        return None  # same-source layering such as text behind a traveler
    if any(all(k["v"] == v for k in keys)
           for name, v in (("brightness", 0), ("invert", 1))
           if (keys := child.get("tracks", {}).get(name))):  # fmt: skip
        return None  # an intentionally coloured silhouette or negative
    plates: list[dict[str, Any]] = [la for la in layers if la["type"] == "video_region"
              and not la.get("cutout") and not invisible_region(la)
              and la["startMs"] < b and a < la["endMs"]
              and la.get("zIndex", 0) < child.get("zIndex", 0)]  # fmt: skip
    plate: dict[str, Any] | None = max(
        reversed(plates), key=lambda la: la.get("zIndex", 0), default=None
    )
    if plate is None or plate["startMs"] > a or plate["endMs"] < b or plate.get("timeMap"):
        return None
    boxes = [child.get("geometry", {}).get("keyframes", []), plate["geometry"]["keyframes"]]
    rects = {tuple(k[c] for c in "xywh") for keys in boxes for k in keys}
    if not all(boxes) or len(rects) != 1 or plate.get("mask") or plate.get("blend"):
        return None
    keys = plate.get("tracks", {}).get("clipProgress", []) if plate.get("clip") else []
    last_closed = max((k["tMs"] for k in keys if k["v"] < 1), default=-1)
    open_at = next((k["tMs"] for k in keys if k["tMs"] > last_closed), 0)
    if keys and (keys[-1]["v"] < 1 or a - plate["startMs"] < open_at):
        return None
    return plate


def places_clash(subject: str | None, plate: str | None) -> bool:
    """A rooftop subject over a street plate, a trail walker over a river view..."""
    return frozenset((subject, plate)) in _PLACE_CLASHES


def context_mismatch(
    project: dict[str, Any], child: dict[str, Any], anchor: dict[str, Any],
    descriptions: dict[str, list[Description]], start: int, end: int,
) -> bool:  # fmt: skip
    """Check realistic foreground over an unrelated plate before spending time on the matte."""
    plate = context_pair(project["layers"], child, anchor)
    if plate is None:
        return False
    source, background = anchor["slot"]["source"], plate["slot"]["source"]
    if background is None or source["assetId"] == background["assetId"]:
        return False
    offset = background["inMs"] - plate["startMs"]
    a, b = child["startMs"], child["endMs"]
    fg = _scene_place(descriptions.get(source["assetId"], []), start, end)
    bg = _scene_place(descriptions.get(background["assetId"], []), a + offset, b + offset)
    return places_clash(fg, bg)


def tag_settings(
    template: dict[str, Any], slots: list[SlotSpec], candidates: dict[str, list[Candidate]],
    descriptions: dict[str, list[Description]],
) -> tuple[list[SlotSpec], dict[str, list[Candidate]]]:  # fmt: skip
    """Give the global search what `context_mismatch` will judge: each candidate of a person
    cut-out's own slot and of the plate under it gets its setting over the cut-out's time
    (keyed by the cut-out's id), and both slots name each other, so the beam can avoid a pair
    whose cut-out would be dropped (v26's cliff walker over a river view)."""
    regions = {la["slot"]["slotId"]: la for la in template["layers"]
               if la["type"] == "video_region" and "cutout" not in la}  # fmt: skip
    clashes: dict[str, list[tuple[str, str]]] = {}
    for child in template["layers"]:
        cut = child.get("cutout") if child["type"] == "video_region" else None
        anchor = regions.get(cut.get("continues", "")) if cut else None
        if cut is None or anchor is None or cut["subject"] not in PEOPLE:
            continue
        plate = context_pair(template["layers"], child, anchor)
        if plate is None:
            continue
        for layer, other in ((anchor, plate), (plate, anchor)):
            sid, shift = layer["slot"]["slotId"], child["startMs"] - layer["startMs"]
            span = child["endMs"] - child["startMs"]
            candidates[sid] = [
                replace(c, places=(*c.places, (child["id"], _scene_place(
                    descriptions.get(c.window.asset_id, []),
                    c.window.in_ms + shift, c.window.in_ms + shift + span))))
                for c in candidates.get(sid, [])
            ]  # fmt: skip
            clashes.setdefault(sid, []).append((other["slot"]["slotId"], child["id"]))
    tagged = [replace(s, clashes=tuple(clashes.get(s.slot_id, ()))) for s in slots]
    return tagged, candidates


_SUBJECT_LABELS = {
    "food": frozenset(
        {
            "food",
            "meal",
            "fruit",
            "vegetable",
            "bread",
            "rice",
            "noodles",
            "dessert",
            "dumpling",
            "dumplings",
            "cake",
            "sandwich",
            "soup",
        }
    ),
    "vehicle": frozenset(
        {
            "car",
            "cars",
            "automobile",
            "truck",
            "bus",
            "train",
            "locomotive",
            "tram",
            "boat",
            "boats",
            "ship",
            "ferry",
            "motorcycle",
            "bike",
            "scooter",
            "airplane",
            "bicycle",
            "jeep",
            "van",
            "helicopter",
        }
    ),
}


def foreground_boxes(
    desc: Description, kind: str, anchor_subject: str | None, labels: Labels
) -> list[Box]:
    """When a typed object anchors a generic matte, use grounded boxes of that class."""
    candidates = subjects_of(desc, kind, labels, labels.separable_area)
    required = _SUBJECT_LABELS.get(anchor_subject or "") if kind in ("object", "any") else None
    if not required:
        return candidates
    return [
        box
        for box in candidates
        if required.intersection(re.findall(r"[a-z]+", box.label.lower())[-1:])
    ]


def person_handle_boxes(desc: Description, labels: Labels) -> list[Box]:
    """A carried traveler needs their head and both sides present in the source."""
    return [
        box for box in foreground_boxes(desc, "person", None, labels)
        if box.x0 > 0.025 and box.x1 < 0.975 and box.y0 > 0.025
    ]  # fmt: skip


CUTOUT_KIND = {"person": "person", "people": "people", "object": "object", "foreground": "any"}


def lead_span(cut: dict[str, Any], anchor: dict[str, Any]) -> tuple[int, int]:
    """Where cut-out `cut` takes its subject from, in ms from its anchor slot's start: its own
    time, or only its first frame when held (a held matte shows that frame throughout)."""
    start = cut["startMs"] - anchor["startMs"]
    return start, start + 1 if cut.get("timeMap") else cut["endMs"] - anchor["startMs"]


def on_screen(
    cut: dict[str, Any], out_aspect: float, footage_aspect: float, crop: dict[str, float] | None
) -> Callable[[Box], Box]:
    """Where a source box shows on screen (0-1 of the output, clipped to the cut-out's box) when
    drawn in cut-out `cut`'s box: cover fit of the `crop` (whole frame when None), as the
    renderer does."""
    k = max(cut["geometry"]["keyframes"], key=lambda k: k["w"] * k["h"])
    slot_aspect = k["w"] * out_aspect / max(k["h"], 1e-6)
    c = crop or {"x": 0.0, "y": 0.0, "w": 1.0, "h": 1.0}
    aspect = footage_aspect * c["w"] / c["h"]

    def place(b: Box) -> Box:
        inner = Box(b.label, (b.x0 - c["x"]) / c["w"], (b.y0 - c["y"]) / c["h"],
                    (b.x1 - c["x"]) / c["w"], (b.y1 - c["y"]) / c["h"])  # fmt: skip
        s = to_slot(inner, slot_aspect, aspect)
        x0, x1 = max(0.0, s.x0), max(max(0.0, s.x0), min(1.0, s.x1))
        y0, y1 = max(0.0, s.y0), max(max(0.0, s.y0), min(1.0, s.y1))
        return Box(b.label, k["x"] + x0 * k["w"], k["y"] + y0 * k["h"],
                   k["x"] + x1 * k["w"], k["y"] + y1 * k["h"])  # fmt: skip

    return place


def subject_height(
    cut: dict[str, Any], out_aspect: float, footage_aspect: float, crop: dict[str, float] | None
) -> Callable[[Box], float]:
    """A source box's visible height on screen (0-1 of the output), see `on_screen`."""
    place = on_screen(cut, out_aspect, footage_aspect, crop)
    return lambda b: (lambda p: p.y1 - p.y0)(place(b))


def _covers(a: Box, b: Box) -> float:
    """Share of box `b` that box `a` covers."""
    w = max(0.0, min(a.x1, b.x1) - max(a.x0, b.x0))
    h = max(0.0, min(a.y1, b.y1) - max(a.y0, b.y0))
    area = (b.x1 - b.x0) * (b.y1 - b.y0)
    return w * h / area if area > 0 else 0.0


CAP_HEIGHT = 0.72  # capital letters' ink height / font size (Reel titles are caps-heavy)


def _ink_box(text: dict[str, Any], width: int, height: int) -> Box:
    """Where a title's letters are: `text_box`'s width without its margin, the cap height
    centred on the text's position. `text_box` pads for line height and a margin (it keeps
    footage clear of text); v22's padded "JAPAN" reached the frame top and 0.57 down while
    its letters span 0.11-0.45, so a head below the letters counted as covering them."""
    x, _, w, _ = text_box(text, width, height)
    style = text.get("style", {})
    half = CAP_HEIGHT * style.get("sizeRel", 0.05) * style.get("scaleY", 1.0) / 2
    cy = text["position"]["y"]
    return Box(text["id"], x + TEXT_MARGIN, cy - half, x + w - TEXT_MARGIN, cy + half)


def covered_title(doc: dict[str, Any], cut: dict[str, Any]) -> tuple[Box, float] | None:
    """The title a cut-out's subject stands in front of in the reference (text drawn between
    its shot and it, while it shows, that `subjectBox` overlaps), and how much of the title's
    box the reference subject covers; None when it covers none (v8's corner labels)."""
    ref = cut["cutout"].get("subjectBox")
    if ref is None:
        return None
    order = {la["id"]: i for i, la in enumerate(doc["layers"])}

    def z(la: dict[str, Any]) -> tuple[int, int]:  # paint order, as the renderer
        return int(la.get("zIndex", 0)), order[la["id"]]

    anchor = next((la for la in doc["layers"] if la["type"] == "video_region" and "cutout" not in la
                   and la["slot"]["slotId"] == cut["cutout"].get("continues")), None)  # fmt: skip
    subject = Box("ref", ref["x"], ref["y"], ref["x"] + ref["w"], ref["y"] + ref["h"])
    best: tuple[Box, float] | None = None
    for text in doc["layers"]:
        meets = text["startMs"] < cut["endMs"] and cut["startMs"] < text["endMs"]
        if text["type"] != "text" or not meets:
            continue
        if not z(text) < z(cut) or (anchor is not None and not z(anchor) < z(text)):
            continue
        title = _ink_box(text, doc["meta"]["width"], doc["meta"]["height"])
        share = _covers(subject, title)
        if share > 0 and (best is None or share > best[1]):
            best = (title, share)
    return best


def title_fit(
    target: tuple[Box, float] | None, place: Callable[[Box], Box], share_min: float
) -> Callable[[Box], bool] | None:
    """Whether a subject box, placed on screen, covers the title about as the reference's did
    (at least `share_min` x its share): v32's opener stood below "VLOG 002", so the title-behind
    effect never showed."""
    if target is None:
        return None
    title, share = target
    return lambda b: _covers(place(b), title) >= share_min * share


def lead_boxes(
    desc: Description, cut: dict[str, Any], anchor: dict[str, Any], labels: Labels,
    place: Callable[[Box], Box] | None = None, fits_title: Callable[[Box], bool] | None = None,
) -> list[Box]:  # fmt: skip
    """Subjects cut-out `cut` can be made from in one described frame of its anchor's clip: a
    person carried past the shot needs head and both sides in view; a generic matte over a
    typed shot (a plate, a train) needs a box of that type, and over a shot of no people never
    a person (v24's stall lead cut out a man for hands holding food). With the reference
    subject's box (`subjectBox`) and `place` (a box → where it shows on screen) it must also be
    about as tall (a distant figure inside v26's panel window does not read), not cut off by a
    side or the top the reference's subject stays clear of (v26's ridge cut out only an arm),
    and a prop about the reference's shape (v24's balloon and lamppost leads took a row of
    rooftops and a block of building)."""
    kind = cut["cutout"]["subject"]
    subject = anchor["slot"].get("signature", {}).get("subject")
    if kind == "person" and cut["endMs"] > anchor["endMs"]:
        boxes = person_handle_boxes(desc, labels)
    else:
        boxes = foreground_boxes(desc, CUTOUT_KIND[kind], subject, labels)
    prop = kind in ("object", "foreground") and subject not in PEOPLE
    if prop:
        boxes = [b for b in boxes if b.label.lower() not in labels.person]
    ref = cut["cutout"].get("subjectBox")
    if ref is None or place is None:
        return boxes
    allowed = open_edges(ref) | {"bottom"}  # cut at the waist is ordinary framing
    shape = ref["w"] / max(ref["h"], 1e-6)
    out = []
    for b in boxes:
        p = place(b)
        w, h = p.x1 - p.x0, p.y1 - p.y0
        if h < labels.subject_scale_min * ref["h"] or cut_off(b) - allowed:
            continue
        if fits_title is not None and not fits_title(b):
            continue
        if (
            prop
            and not 1 / labels.shape_ratio_max
            <= (w / max(h, 1e-6)) / shape
            <= labels.shape_ratio_max
        ):
            continue
        out.append(b)
    return out


PEOPLE = frozenset({"person", "people"})
Lead = tuple[dict[str, Any], tuple[Box, float] | None]  # a cut-out and the title it covers


def needs_no_person(background: dict[str, Any], mask: dict[str, Any]) -> tuple[int, int] | None:
    """Timeline (start, end) where the person cut-out `mask` shows together with `background`,
    a visible shot of another slot that had no person in the reference; there a person in the
    user's shot reads as the same person twice. None otherwise: over a shot the reference itself
    filled with people, the pairing IS the edit (v26: the hikers cut out over the hikers)."""
    if mask.get("cutout", {}).get("subject") not in PEOPLE:
        return None
    if background["type"] != "video_region" or "cutout" in background:
        return None
    if background["slot"]["slotId"] == mask["cutout"].get("continues") or invisible_region(
        background
    ):
        return None
    if background["slot"].get("signature", {}).get("subject") in PEOPLE:
        return None
    start = max(background["startMs"], mask["startMs"])
    end = min(background["endMs"], mask["endMs"])
    return (start, end) if start < end else None


def person_mask_fit(
    layer: dict[str, Any], cutouts: list[dict[str, Any]], doc: dict[str, Any] | None = None
) -> tuple[list[tuple[int, int]], list[tuple[int, int]], list[Lead]]:
    """What the slot's window must give the cut-outs around it: spans with no person (exactly
    where `cutout._person_elsewhere` would drop a cut-out), a continuing person matte's handles
    (ms from the slot's start), and the cut-outs continuing it (`leads`)."""
    start, end = layer["startMs"], layer["endMs"]
    slot = layer["slot"]["slotId"]
    clean: list[tuple[int, int]] = []
    handles = []
    leads: list[Lead] = []
    for mask in cutouts:
        if mask["cutout"].get("continues") == slot:
            leads.append((mask, covered_title(doc, mask) if doc else None))
            person = mask["cutout"].get("subject") in PEOPLE
            if person and (mask["startMs"] < start or mask["endMs"] > end):
                handles.append((mask["startMs"] - start, mask["endMs"] - start))
        elif (span := needs_no_person(layer, mask)) is not None:
            clean.append((span[0] - start, span[1] - start))
    return clean, handles, leads


def mask_score(
    window: Window, descriptions: list[Description], shots: list[Shot],
    needs: tuple[list[tuple[int, int]], list[tuple[int, int]], list[Lead]],
    anchor: dict[str, Any], labels: Labels, unmade: float,
    aspects: tuple[float, float] | None = None,
) -> float:  # fmt: skip
    """`unmade` (a score factor) when a cut-out would not be made on this window, else 1: a
    person on the plate where a person cut-out shows over it, a continuing person matte
    without continuous source handles, or a continuing cut-out whose subject is missing at its
    own moment (`lead_span`, `lead_boxes`: what the planner will look for)."""
    clean, handles, leads = needs
    for start, end in clean:
        plate = in_window(descriptions, window.in_ms + start, window.in_ms + end)
        if any(subjects_of(d, "person", labels, labels.min_area) for d in plate):
            return unmade
    for start, end in handles:
        lo, hi = window.in_ms + start, window.in_ms + end
        if not any(
            s.start_ms <= min(lo, window.in_ms) and max(hi, window.out_ms) <= s.end_ms
            for s in shots
        ):
            return unmade
        if descriptions and not any(
            person_handle_boxes(d, labels) for d in in_window(descriptions, lo, hi)
        ):
            return unmade
    for cut, title in leads if descriptions else []:
        lo, hi = lead_span(cut, anchor)
        seen_lead = in_window(descriptions, window.in_ms + lo, window.in_ms + hi)
        # `aspects` (output, footage): sized and placed against the reference, centre crop assumed
        place = on_screen(cut, *aspects, None) if aspects else None
        fits = title_fit(title, place, labels.cover_share) if place else None
        if not any(lead_boxes(d, cut, anchor, labels, place, fits) for d in seen_lead):
            return unmade
    return 1.0
