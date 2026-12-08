"""On-screen text of a reference Reel: where it is, what it says, how it is styled.

Glyphs are found on a frame where the text sits alone on the background (no footage on
screen), which makes them trivial to separate. What they say is read with Tesseract, a free
open-source OCR engine run as a local binary. The font is the nearest of a configured candidate
list (fonts.py); it is never claimed to be the exact font (FONT_APPROXIMATED).
"""

from __future__ import annotations

import itertools
import shutil
import subprocess
from dataclasses import dataclass, replace
from pathlib import Path
from statistics import median
from typing import Any

from .fonts import FontMatch

OCR_TIMEOUT_S = 60


@dataclass(frozen=True, slots=True)
class TextGroup:
    """One piece of text that becomes one text layer."""

    x0: int
    y0: int
    x1: int
    y1: int
    glyph_gaps: tuple[int, ...]  # horizontal gaps between neighbouring glyphs, px
    colour: str  # "#RRGGBB" average of the glyph pixels

    @property
    def height(self) -> int:
        return self.y1 - self.y0


def _runs(flags: list[bool], max_gap: int = 0) -> list[tuple[int, int]]:
    """[start, end) runs of True, joining runs separated by at most `max_gap` False values."""
    out: list[tuple[int, int]] = []
    start: int | None = None
    for i, on in enumerate([*flags, False]):
        if on and start is None:
            start = i
        elif not on and start is not None:
            if out and start - out[-1][1] <= max_gap:
                out[-1] = (out[-1][0], i)
            else:
                out.append((start, i))
            start = None
    return out


def find_groups(
    rgb: bytes, width: int, height: int, cfg: dict[str, Any], frame_height: int | None = None
) -> list[TextGroup]:
    """Pure: text groups on a text-only frame (packed RGB bytes). `frame_height`: the full
    frame's height when `rgb` is a crop of it (the tallest plausible line is relative to it)."""
    limit = cfg["ink_luma"]
    # the strongest channel, not luma: red text (v3's "MUNNAR", luma ~74) is ink on black
    # too; for white or grey text both are the same
    ink = [max(rgb[i : i + 3]) > limit for i in range(0, width * height * 3, 3)]
    row_has_ink = [any(ink[y * width : (y + 1) * width]) for y in range(height)]
    groups: list[TextGroup] = []
    for y0, y1 in _runs(row_has_ink, max_gap=2):
        if y1 - y0 > cfg["max_line_height"] * (frame_height or height):
            continue
        col_has_ink = [any(ink[y * width + x] for y in range(y0, y1)) for x in range(width)]
        glyphs = _runs(col_has_ink)
        if not glyphs:
            continue
        # a gap much wider than the line is tall separates independent pieces of text
        split_at = cfg["word_gap_lines"] * (y1 - y0)
        gaps = [b[0] - a[1] for a, b in itertools.pairwise(glyphs)]
        # with too few gaps to know the line's normal spacing, the line height alone decides
        typical = median(gaps) if len(gaps) >= 3 else 0
        pieces: list[list[tuple[int, int]]] = [[glyphs[0]]]
        for glyph, gap in zip(glyphs[1:], gaps, strict=True):
            if gap > max(split_at, 3 * typical):
                pieces.append([glyph])
            else:
                pieces[-1].append(glyph)
        for piece in pieces:
            x0, x1 = piece[0][0], piece[-1][1]
            # Colour from the solid core of the glyphs: anti-aliased edge pixels are blended
            # with the background and would make the text look darker than it is. The median
            # of the core, not its mean: the fill is the value most core pixels share, and
            # the core's last half-blended edge pixels would still pull a mean below it.
            pixels = [
                rgb[(y * width + x) * 3 : (y * width + x) * 3 + 3]
                for y in range(y0, y1)
                for x in range(x0, x1)
                if ink[y * width + x]
            ]
            brightest = max(sum(p) for p in pixels)
            core = [p for p in pixels if sum(p) >= 0.9 * brightest]
            colour = "#" + "".join(f"{round(median(p[c] for p in core)):02X}" for c in range(3))
            inner = tuple(b[0] - a[1] for a, b in itertools.pairwise(piece))
            groups.append(TextGroup(x0, y0, x1, y1, inner, colour))
    return groups


def style_of(
    group: TextGroup, frame_height: int, cfg: dict[str, Any], font: FontMatch | None = None
) -> tuple[float, float]:
    """(sizeRel, letterSpacing in em) from cap height and glyph gaps.

    With a matched font its own proportions are used; otherwise typical sans-serif ones.
    """
    if font is not None:
        size_px = group.height / font.ink_height_em
        return round(size_px / frame_height, 4), round(max(0.0, font.tracking_em), 3)
    size_px = group.height / cfg["cap_height_ratio"]
    gap = median(group.glyph_gaps) if group.glyph_gaps else 0.0
    spacing = max(0.0, gap / size_px - cfg["side_bearing_em"])
    return round(size_px / frame_height, 4), round(spacing, 3)


def ink_coverage(rgb: bytes, width: int, group: TextGroup) -> list[float]:
    """The group's ink box as coverage 0-1 (anti-aliasing kept), row-major. Black is 0; the
    group's own colour is 1 (measured on the strongest channel, as `find_groups` finds ink)."""
    core = max(int(group.colour[i : i + 2], 16) for i in (1, 3, 5))
    return [
        min(1.0, max(rgb[i : i + 3]) / max(1, core))
        for y in range(group.y0, group.y1)
        for i in range((y * width + group.x0) * 3, (y * width + group.x1) * 3, 3)
    ]


def clean_ocr(raw: str) -> str:
    """Tidy OCR output: one line; letter-spaced words ("H I M A C H A L") are joined."""
    words = " ".join(raw.split()).split(" ")
    if len(words) > 1 and all(len(w) == 1 for w in words):
        return "".join(words)
    return " ".join(words)


def sure_words(tsv: str, min_conf: float) -> tuple[str, float, tuple[int, int] | None] | None:
    """Pure: (line, mean confidence, pixel span) of a Tesseract TSV page's confident words;
    None when fewer than two letters or digits remain (marks and lights read as text). The
    span is given only when words were dropped: the line's box then has to shrink to it."""
    rows = [c for c in (r.split("\t") for r in tsv.splitlines()[1:])
            if len(c) >= 12 and c[11].strip() and float(c[10]) >= 0]  # fmt: skip
    kept = [c for c in rows if float(c[10]) >= min_conf and any(ch.isalnum() for ch in c[11])]
    line = clean_ocr(" ".join(c[11].strip() for c in kept))
    if sum(ch.isalnum() for ch in line) < 2:
        return None
    span = (min(int(c[6]) for c in kept), max(int(c[6]) + int(c[8]) for c in kept))
    mean = sum(float(c[10]) for c in kept) / len(kept)
    return line, mean, span if len(kept) < len(rows) else None


def read_group(
    src: Path, frame: int, group: TextGroup, min_conf: float,
    pad: int = 10, scales: tuple[int, ...] = (4, 2, 1),
) -> tuple[str, TextGroup] | None:  # fmt: skip
    """OCR one group: its words and its box around them, or None when nothing is read for
    sure. Without Tesseract the text is "TEXT". Tesseract reads best at a certain glyph size:
    each enlargement in `scales` is tried and the most confident reading kept (4x alone read
    nothing of v3's 90 px "MUNNAR")."""
    if shutil.which("tesseract") is None:
        return "TEXT", group
    x, y = max(0, group.x0 - pad), max(0, group.y0 - pad)
    w, h = group.x1 - group.x0 + 2 * pad, group.y1 - group.y0 + 2 * pad
    crop = f"crop='min({w},iw-{x})':'min({h},ih-{y})':{x}:{y}"  # the pad can pass the edge
    best: tuple[float, str, TextGroup] | None = None
    for scale in scales:
        # enlarge and invert: OCR engines are trained on dark text over a light page
        graph = f"select=eq(n\\,{frame}),{crop},scale=iw*{scale}:ih*{scale}:flags=lanczos,negate"
        image = subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-i", str(src), "-vf", graph, "-frames:v", "1",
             "-f", "image2pipe", "-c:v", "png", "-"],
            capture_output=True, check=True, timeout=OCR_TIMEOUT_S,
        ).stdout  # fmt: skip
        out = subprocess.run(
            ["tesseract", "stdin", "stdout", "--psm", "7", "-l", "eng", "tsv"],
            input=image, capture_output=True, check=False, timeout=OCR_TIMEOUT_S,
        )  # fmt: skip
        read = sure_words(out.stdout.decode("utf-8", "replace"), min_conf)
        if read is None or (best is not None and read[1] <= best[0]):
            continue
        box = group
        if read[2] is not None:
            left, right = (x + round(edge / scale) for edge in read[2])
            box = replace(group, x0=max(group.x0, left), x1=min(group.x1, right), glyph_gaps=())
        best = (read[1], read[0], box)
    return (best[1], best[2]) if best else None


def read_groups(
    src: Path, frame: int, groups: list[TextGroup], min_conf: float
) -> tuple[list[str], list[TextGroup], list[dict[str, str]]]:
    """(words, boxes, warnings) of the groups that read for sure."""
    reads = [read_group(src, frame, g, min_conf) for g in groups]
    found = [r for r in reads if r]
    warnings = []
    if len(found) < len(reads):
        message = f"{len(reads) - len(found)} bright shape(s) on a black screen could not be "
        message += "read as text and were left out."
        warnings.append({"code": "LOW_CONFIDENCE", "message": message})
    return [r[0] for r in found], [r[1] for r in found], warnings
