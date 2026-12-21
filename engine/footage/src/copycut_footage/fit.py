"""How well a window serves a slot (ADR 0004), from the clip's stored descriptions (describe.py).

- `needs_fit`: the slot's needs (`copycut_schema.needs.slot_needs`): the subject it needs is
  there (big enough to cut out when `separable`), and stays out of the `keepClear` areas once the
  footage is cover-fitted into the slot's box (centre crop, as the renderer without a crop).
- `subject_fit`: what the reference shot showed (`signature.subject`), as a soft preference.

Labels are the model's own words; which words mean a person, and which are ignored (body parts,
faces, clothing: never used), is config (`[describe.labels]`). Each is 0-1, or None when there is
nothing to judge (no need, no description), so the term is left out rather than guessed.
"""

from __future__ import annotations

import re
from bisect import bisect_left
from dataclasses import dataclass
from statistics import fmean, median
from typing import TYPE_CHECKING, Any

import numpy as np

from .describe import Box, Description

if TYPE_CHECKING:
    from .camera import Stabilization
    from .candidates import Shot, Window


@dataclass(frozen=True, slots=True)
class Labels:
    person: frozenset[str]
    ignored: frozenset[str]
    min_area: float  # a box smaller than this share of the frame is background detail
    separable_area: float  # a subject to cut out must be at least this big
    scenery_max_person: float  # scenery: no person bigger than this
    subject_scale_min: float  # a cut-out subject: on-screen height >= this x the reference's
    cover_share: float  # ... and covering >= this x the reference's share of a title behind it
    shape_ratio_max: (
        float  # a prop: its on-screen width/height within this factor of the reference's
    )


def _area(b: Box) -> float:
    return max(0.0, b.x1 - b.x0) * max(0.0, b.y1 - b.y0)


def in_window(descs: list[Description], in_ms: int, out_ms: int) -> list[Description]:
    """Descriptions inside [in_ms, out_ms), else the one nearest the window's middle."""
    if not descs:
        return []
    times = [d.t_ms for d in descs]
    inside = descs[bisect_left(times, in_ms) : bisect_left(times, out_ms)]
    if inside:
        return inside
    mid = (in_ms + out_ms) // 2
    return [min(descs, key=lambda d: abs(d.t_ms - mid))]


def _people(d: Description, lab: Labels, min_area: float) -> list[Box]:
    return [b for b in d.boxes if b.label.lower() in lab.person and _area(b) >= min_area]


def _things(d: Description, lab: Labels) -> list[Box]:
    skip = lab.person | lab.ignored
    return [b for b in d.boxes if b.label.lower() not in skip and _area(b) >= lab.min_area]


def subjects_of(d: Description, kind: str, lab: Labels, min_area: float) -> list[Box]:
    if kind in ("person", "people"):
        found = _people(d, lab, min_area)
        return found if len(found) >= (2 if kind == "people" else 1) else []
    if kind == "object":
        return [b for b in _things(d, lab) if _area(b) >= min_area]
    return [b for b in _people(d, lab, min_area) + _things(d, lab) if _area(b) >= min_area]


def to_slot(b: Box, slot_aspect: float, footage_aspect: float) -> Box:
    """A footage box (0-1 of the frame) in the slot box's 0-1 units after a centre cover crop."""
    if footage_aspect > slot_aspect:  # wider footage: sides cropped
        s = slot_aspect / footage_aspect
        lo = (1 - s) / 2
        return Box(b.label, (b.x0 - lo) / s, b.y0, (b.x1 - lo) / s, b.y1)
    s = footage_aspect / slot_aspect  # taller footage: top and bottom cropped
    lo = (1 - s) / 2
    return Box(b.label, b.x0, (b.y0 - lo) / s, b.x1, (b.y1 - lo) / s)


def framing_fit(
    shot_type: str | None, descs: list[Description], lab: Labels, edge: float, face_max: float,
    slot_aspect: float, footage_aspect: float, crop: dict[str, float] | None,
    stabilization: Stabilization | None, in_ms: int,
) -> float | None:  # fmt: skip
    """Check the main person and any large face against the actual visible crop."""
    tight = shot_type in ("close", "extreme_close", "detail")
    base = crop or {"x": 0.0, "y": 0.0, "w": 1.0, "h": 1.0}
    ratio = slot_aspect / footage_aspect
    zoom = stabilization.zoom if stabilization is not None else 1.0
    w, h = min(base["w"], base["h"] * ratio) / zoom, min(base["h"], base["w"] / ratio) / zoom
    marks = []
    for d in descs:
        x = base["x"] + (base["w"] - w) / 2
        y = base["y"] + (base["h"] - h) / 2
        if stabilization is not None:
            x += float(np.interp(d.t_ms - in_ms, stabilization.times, stabilization.offsets[:, 0]))
            y += float(np.interp(d.t_ms - in_ms, stabilization.times, stabilization.offsets[:, 1]))
        people = _people(d, lab, lab.min_area)
        faces = [b for b in d.boxes if b.label.lower() in ("face", "human face", "head")]
        if people:
            main = max(people, key=_area)
            visible = _covered(main, {"x": x, "y": y, "w": w, "h": h})
            # Detector boxes are clipped to the source frame. A large torso cut at the top
            # has already lost the head if there is no visible face in that person's box.
            if (
                main.y0 <= edge
                and _area(main) * visible >= 0.12 * w * h
                and not any(
                    _covered(
                        face,
                        {
                            "x": main.x0,
                            "y": main.y0,
                            "w": main.x1 - main.x0,
                            "h": main.y1 - main.y0,
                        },
                    )
                    > 0.5
                    for face in faces
                )
            ):
                return 0.0
        if people and not tight:
            b = max(people, key=_area)
            marks.append(
                float(
                    b.x0 >= x - edge
                    and b.y0 >= y - edge
                    and b.x1 <= x + w + edge
                    and b.y1 <= y + h + edge
                )
            )
        for face in faces:
            area = max(0.0, min(face.x1, x + w) - max(face.x0, x)) * max(
                0.0, min(face.y1, y + h) - max(face.y0, y)
            )
            if area <= 0:
                continue
            # A partly visible foreground face is distracting even in a close shot.
            if area >= lab.min_area * w * h and (
                face.y0 <= edge
                or face.x0 < x - edge
                or face.y0 < y - edge
                or face.x1 > x + w + edge
                or face.y1 > y + h + edge
            ):
                return 0.0
            if not tight:
                marks.append(float(area <= face_max * w * h))
    return fmean(marks) if marks else None


def _covered(b: Box, area: dict[str, float]) -> float:
    """Share of box `b` inside the keep-clear `area` (both in slot units)."""
    x0, y0 = max(b.x0, area["x"]), max(b.y0, area["y"])
    x1, y1 = min(b.x1, area["x"] + area["w"]), min(b.y1, area["y"] + area["h"])
    inter = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    return inter / _area(b) if _area(b) > 0 else 0.0


def needs_fit(
    needs: dict[str, Any], descs: list[Description], slot_aspect: float, footage_aspect: float,
    lab: Labels,
) -> float | None:  # fmt: skip
    """0-1 over the window's described frames; None when the slot needs nothing or the window
    has no description."""
    subject = needs.get("subject")
    clear = needs.get("keepClear", [])
    if not descs or (subject is None and not clear):
        return None
    per_frame = []
    for d in descs:
        parts = []
        if subject is not None:
            size = lab.separable_area if subject.get("separable") else lab.min_area
            parts.append(1.0 if subjects_of(d, subject["kind"], lab, size) else 0.0)
        if clear:
            kind = subject["kind"] if subject is not None else "any"
            boxes = [to_slot(b, slot_aspect, footage_aspect)
                     for b in subjects_of(d, kind, lab, lab.min_area)]  # fmt: skip
            worst = max((_covered(b, a) for b in boxes for a in clear), default=0.0)
            parts.append(1.0 - worst)
        per_frame.append(fmean(parts))
    return fmean(per_frame)


def subject_fit(subject: str | None, descs: list[Description], lab: Labels) -> float | None:
    """0-1: how many described frames show what the reference shot showed. None for subjects
    the labels cannot tell (text, other) or without descriptions."""
    if not descs or subject in (None, "text", "other"):
        return None
    hits = []
    for d in descs:
        people = _people(d, lab, lab.min_area)
        if subject == "person":
            hits.append(len(people) >= 1)
        elif subject == "people":
            hits.append(len(people) >= 2)
        elif subject == "scenery":
            hits.append(not any(_area(b) > lab.scenery_max_person for b in people))
        else:  # object, food, vehicle, animal: something other than people stands out
            hits.append(bool(_things(d, lab)))
    return fmean(1.0 if h else 0.0 for h in hits)


def subject_crop(
    descs: list[Description], kind: str, slot_aspect: float, footage_aspect: float, lab: Labels,
    min_shift: float,
) -> dict[str, float] | None:  # fmt: skip
    """The largest slot-shaped crop of the footage (source-relative x, y, w, h) centred on the
    subject: the median centre of the biggest box of `kind` over the window's described frames
    (one odd frame cannot yank it). None when the footage already has the slot's shape, nothing
    was found, or it would move the view less than `min_shift` from the plain centre crop."""
    if abs(footage_aspect - slot_aspect) < 1e-3 or not descs:
        return None
    centres = []
    for d in descs:
        boxes = subjects_of(d, kind, lab, lab.min_area)
        if boxes:
            b = max(boxes, key=_area)
            centres.append(((b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2))
    if not centres:
        return None
    cx, cy = median(c[0] for c in centres), median(c[1] for c in centres)
    if footage_aspect > slot_aspect:  # wider footage: slide the crop sideways
        w = slot_aspect / footage_aspect
        x = min(max(cx - w / 2, 0.0), 1 - w)
        crop = {"x": x, "y": 0.0, "w": w, "h": 1.0}
        shift = abs(x - (1 - w) / 2)
    else:  # taller footage: slide it up or down
        h = footage_aspect / slot_aspect
        y = min(max(cy - h / 2, 0.0), 1 - h)
        crop = {"x": 0.0, "y": y, "w": 1.0, "h": h}
        shift = abs(y - (1 - h) / 2)
    return {k: round(v, 4) for k, v in crop.items()} if shift >= min_shift else None


@dataclass(frozen=True, slots=True)
class RoleWords:
    prefer: dict[str, frozenset[str]]  # role → caption words that suit it
    avoid: dict[str, frozenset[str]]  # role → caption words that do not


def role_fit(role: str | None, descs: list[Description], words: RoleWords) -> float | None:
    """0-1: how well the window's captions suit the slot's role (an opening that sets the scene,
    a closing that feels like an ending: a trip Reel ended on a road and felt unfinished).
    Per described frame: 0 if a caption names something to avoid, 1 if it names something
    preferred, else 0.5. None for slots without a role or windows without descriptions."""
    if role is None or role not in words.prefer or not descs:
        return None
    prefer, avoid = words.prefer[role], words.avoid.get(role, frozenset())
    per_frame = []
    for d in descs:
        said = set(re.findall(r"[a-z]+", d.caption.lower()))
        per_frame.append(0.0 if said & avoid else 1.0 if said & prefer else 0.5)
    return fmean(per_frame)


def sideways(descs: list[Description], lab: Labels, min_people: int, wide_ratio: float) -> bool:
    """A clip stored on its side: its people are wider than tall. Upright trip clips: person
    boxes 0.22-0.80 as wide as tall over hundreds of detections; a clip saved sideways: 2.25.
    Needs at least `min_people` person boxes (a clip without people is not judged; people lying
    down could read as sideways)."""
    ratios = sorted(
        (b.x1 - b.x0) / (b.y1 - b.y0)
        for d in descs for b in d.boxes
        if b.label.lower() in lab.person and b.y1 > b.y0
    )  # fmt: skip
    return len(ratios) >= min_people and ratios[len(ratios) // 2] >= wide_ratio


# the reference's shotType as a size class: 0 wide (full body or less), 1 medium, 2 close
SIZE_LEVEL = {
    "extreme_wide": 0,
    "wide": 0,
    "medium": 1,
    "close": 2,
    "extreme_close": 2,
    "detail": 2,
}


def has_detail(seen: list[Description], terms: frozenset[str]) -> bool:
    """Require a described detail in at least half of the sampled frames."""
    supported = 0
    for desc in seen:
        content = " ".join([desc.caption, *(box.label for box in desc.boxes)])
        words = re.findall(r"[a-z]+", content.lower())
        supported += bool(terms.intersection(words))
    return supported > 0 and 2 * supported >= len(seen)


def detail_in_shot(
    descs: list[Description], window: Window, shots: list[Shot], terms: frozenset[str]
) -> bool:
    """A sparse caption may support a short window, but never from across a source cut."""
    if not descs:
        return False
    shot = next(
        (s for s in shots if s.start_ms <= window.in_ms and window.out_ms <= s.end_ms), None
    )
    if shot is None:
        return False
    first = bisect_left(descs, shot.start_ms, key=lambda d: d.t_ms)
    last = bisect_left(descs, shot.end_ms, key=lambda d: d.t_ms)
    return has_detail(in_window(descs[first:last], window.in_ms, window.out_ms), terms)


def size_fit(
    shot_type: str | None,
    seen: list[Description],
    lab: Labels,
    medium_from: float,
    close_from: float,
    *,
    subject: str | None = None,
) -> float | None:
    """1 when the window is as wide / close as the reference shot, 0.5 one size off, 0 two.
    The size is the median, over the window's descriptions, of the biggest person's share of
    the frame. A described window with no people cannot satisfy a tight person shot.
    Scenery size cannot be inferred from object boxes."""
    want = SIZE_LEVEL.get(shot_type or "")
    sizes = [max(_area(b) for b in ppl) for d in seen if (ppl := _people(d, lab, lab.min_area))]
    if want is None or not seen:
        return None
    if not sizes:
        return 0.0 if want == 2 and subject in ("person", "people") else None
    area = median(sizes)
    have = 0 if area < medium_from else 1 if area < close_from else 2
    return 1.0 - 0.5 * abs(want - have)
