"""Pure rules for Florence-2 texts meeting other text layers (florence_text.py): which
reading is the same text, which pixel-path layer a steady reading replaces or contradicts,
and a line that grows word by word."""

from __future__ import annotations

from difflib import SequenceMatcher
from typing import TYPE_CHECKING, Any

from .build import ms

if TYPE_CHECKING:
    from .florence_text import Seen

Box = tuple[int, int, int, int]


def _similar(a: str, b: str) -> bool:
    return SequenceMatcher(None, a.lower(), b.lower()).ratio() >= 0.6


def contradicted(
    layer: dict[str, Any], samples: list[tuple[int, list[tuple[str, Box]]]],
    size: tuple[int, int], fps: int, big_text: float, reads: int,
) -> bool:  # fmt: skip
    """Pure: a pixel-path text Florence never reads, while in at least `reads` samples, and
    half of those inside its time, it reads other big text at the layer's centre (v5: "fic."
    where the kinetic words "I THINK", "I DIED" are; Himachal's "HIMACHAL" is read there)."""
    width, height = size
    cx, cy = layer["position"]["x"] * width, layer["position"]["y"] * height
    inside = [lines for f, lines in samples if layer["startMs"] <= ms(f, fps) <= layer["endMs"]]
    other = 0
    for lines in inside:
        here = [(w, b) for w, b in lines if b[0] <= cx <= b[2] and b[1] <= cy <= b[3]]
        if any(_similar(w, layer["text"]) for w, _ in here):
            return False
        other += any(b[3] - b[1] >= big_text * height for _, b in here)
    return other >= reads and 2 * other >= len(inside)


def _words_within(short: str, long: str) -> bool:
    """Pure: every word of `short` is in `long` (a line growing word by word)."""
    return set(short.lower().split()) <= set(long.lower().split())


def _grows_into(layer: dict[str, Any], words: str, start_ms: int) -> bool:
    """Pure: an earlier reading of a line still growing word by word: its words all in the
    longer reading, and it began first."""
    return layer["startMs"] < start_ms and _words_within(layer["text"], words)


def _replaces(
    seen: Seen, under: list[dict[str, Any]], span: tuple[int, int], cfg: dict[str, Any]
) -> bool:
    """A text the pixel paths already have keeps their layer: they measure font, colour and
    animation from the glyphs. Florence's text (shown over `span`, ms) replaces them only when
    read alike in `steady_reads` samples and each lies `replace_inside` within that time and
    reads otherwise or covers under half of it (v16: a font-cycling "Konkan" read as "INKS").
    Other layers stay: Himachal's scrambling "HIMACHAL" read "BVIVC2AN" for its first 0.6 s,
    v2's subtitle half under a sign in the footage."""
    if seen.count < cfg["steady_reads"]:
        return False
    for la in under:
        length = la["endMs"] - la["startMs"]
        inside = min(la["endMs"], span[1]) - max(la["startMs"], span[0])
        if inside < cfg["replace_inside"] * length:
            return False
        if _similar(la["text"], seen.words) and length >= (span[1] - span[0]) / 2:
            return False
    return True


def brief_sign(seen: Seen, found: list[Seen], width: int, cfg: dict[str, Any]) -> bool:
    """Read in fewer than `steady_reads` samples, its centre more than `brief_off_centre` of
    the width from the middle: a sign in a still shot (29 keys: v22's vending machine, v14's
    shop fronts). Not when a later reading there holds its words: a line still growing
    (v11's "my" before "my Eyes off")."""
    x = (seen.box[0] + seen.box[2]) / 2
    if seen.count >= cfg["steady_reads"] or abs(x / width - 0.5) <= cfg["brief_off_centre"]:
        return False
    return not any(
        o.first > seen.first and o.box[0] <= x <= o.box[2] and _words_within(seen.words, o.words)
        for o in found
    )


def same_place_and_time(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Two text layers for one text: they overlap in time and their centres are within 2% of
    the frame (text over footage found again where the bare-background path already has it).
    Touching counts as overlapping: v3's title is over footage until the frame it goes bare."""
    dx = abs(a["position"]["x"] - b["position"]["x"])
    dy = abs(a["position"]["y"] - b["position"]["y"])
    overlap = bool(a["startMs"] <= b["endMs"] and b["startMs"] <= a["endMs"])
    return overlap and max(dx, dy) < 0.02


def part_of(a: dict[str, Any], b: dict[str, Any], width: int, height: int) -> bool:
    """`a` is a piece of text `b`: its words are inside b's, it overlaps b in time, and its
    centre lies inside b's box (estimated from b's size: ~0.6 em per character, 1 em tall)."""
    words = a["text"].replace(" ", "").lower()
    if not words or words not in b["text"].replace(" ", "").lower() or a["text"] == b["text"]:
        return False
    if not (a["startMs"] < b["endMs"] and b["startMs"] < a["endMs"]):
        return False
    size = b["style"]["sizeRel"] * height
    half_w = 0.6 * size * len(b["text"]) / 2 / width
    half_h = size / 2 / height
    dx = abs(a["position"]["x"] - b["position"]["x"])
    dy = abs(a["position"]["y"] - b["position"]["y"])
    return bool(dx <= half_w and dy <= half_h)
