"""Nearest font from a configured candidate list (CLAUDE.md §5.1 step 5), by synthesis.

Each candidate renders the OCR'd text with `text2image`, the renderer that ships with the
Tesseract install the analyzer already uses for OCR (no extra dependency). The rendered word
is scaled to the reference's ink height, its letter spacing is fitted so the word is as wide as
the reference, and the result is compared with the reference by a soft IoU of ink coverage.
Fitting the spacing first makes the score about letter shapes, not tracking, and needs no
segmentation into glyphs (small letters often touch).

This picks the closest of the fonts installed on the machine. It never claims the exact font:
the template keeps FONT_APPROXIMATED.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

RENDER_TIMEOUT_S = 60
SUPERSAMPLE = 2  # samples per reference pixel side when scaling the rendered word down


@dataclass(frozen=True, slots=True)
class RefText:
    """One piece of text as seen on a text-only frame."""

    text: str  # OCR result
    x0: int  # ink box on the frame
    y0: int
    x1: int
    y1: int


@dataclass(frozen=True, slots=True)
class FontMatch:
    family: str
    score: float  # soft IoU of ink coverage, 0-1
    ink_height_em: float  # ink height of this text / font size, in the matched font
    tracking_em: float  # letter spacing on top of the font's own spacing
    # Where the renderer's layout box centre (what `position` anchors) sits relative to the ink
    # centre, in em: side bearings of the first and last glyph, ascent vs descent.
    box_dx_em: float = 0.0
    box_dy_em: float = 0.0


@dataclass(frozen=True, slots=True)
class _Render:
    pixels: bytes  # gray, ink is dark (text2image draws black on white)
    width: int
    boxes: list[tuple[int, int, int, int]]  # x0, top, x1, bottom per non-space character


def _render(lines: list[str], family: str, cfg: dict[str, Any]) -> _Render | None:
    """Render one text per line with `family`. None when the font or the tool is missing."""
    if shutil.which("text2image") is None or shutil.which("ffmpeg") is None:
        return None
    em = cfg["font_render_ptsize"] * cfg["font_render_dpi"] / 72
    width = round(em * (max(len(t) for t in lines) + 2))
    height = round(em * 2 * (len(lines) + 1))
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "t.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        cmd = [
            "text2image", "--text=t.txt", "--outputbase=r", f"--font={family}",
            f"--fonts_dir={cfg['font_dir']}", f"--fontconfig_tmpdir={tmp}",
            f"--ptsize={cfg['font_render_ptsize']}", f"--resolution={cfg['font_render_dpi']}",
            f"--xsize={width}", f"--ysize={height}", "--margin=0", "--degrade_image=false",
            "--char_spacing=0", "--leading=0",
        ]  # fmt: skip
        done = subprocess.run(cmd, cwd=tmp, capture_output=True, timeout=RENDER_TIMEOUT_S)
        tif, box = Path(tmp) / "r.tif", Path(tmp) / "r.box"
        if done.returncode != 0 or not tif.exists() or not box.exists():
            return None
        gray = subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-i", str(tif), "-frames:v", "1",
             "-f", "rawvideo", "-pix_fmt", "gray", "-"],
            capture_output=True, check=True, timeout=RENDER_TIMEOUT_S,
        ).stdout  # fmt: skip
        boxes = []
        for row in box.read_text("utf-8").splitlines():
            parts = row.split(" ")
            if len(parts) == 6 and parts[0].strip():
                left, bottom, right, top = (int(v) for v in parts[1:5])
                # box files count rows from the bottom of the page
                boxes.append((left, height - top, right, height - bottom))
    if len(gray) < width * height:
        return None
    return _Render(gray[: width * height], width, boxes)


def _tight(r: _Render, box: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """Ink bounding box of one rendered character (the box file may carry padding)."""
    x0, top, x1, bottom = box

    def inked(x: int, y: int) -> bool:
        return r.pixels[y * r.width + x] < 128

    rows = [y for y in range(top, bottom) if any(inked(x, y) for x in range(x0, x1))]
    cols = [x for x in range(x0, x1) if any(inked(x, y) for y in range(top, bottom))]
    if not rows or not cols:
        return box
    return cols[0], rows[0], cols[-1] + 1, rows[-1] + 1


def _score(
    r: _Render, boxes: list[tuple[int, int, int, int]], ref: RefText, cover: list[float]
) -> tuple[float, float, float]:
    """(soft IoU of ink coverage, ink height in render px, tracking in render px).

    The rendered word is scaled to the reference ink height; letter spacing is then the one
    that makes the scaled word exactly as wide as the reference, spread over its gaps.
    """
    top, bottom = min(b[1] for b in boxes), max(b[3] for b in boxes)
    k = (ref.y1 - ref.y0) / max(1, bottom - top)  # rendered px → reference px
    left = boxes[0][0]
    width_render = max(b[2] for b in boxes) - left
    tracking = (ref.x1 - ref.x0 - width_render * k) / max(1, len(boxes) - 1)  # reference px
    w, h = ref.x1 - ref.x0, ref.y1 - ref.y0
    predicted = [0.0] * (w * h)
    step = 1 / SUPERSAMPLE
    for i, (bx0, _, bx1, _) in enumerate(boxes):
        shift = (bx0 - left) * k + i * tracking  # where this glyph starts in the reference box
        for x in range(max(0, int(shift)), min(w, int(shift + (bx1 - bx0) * k) + 2)):
            for y in range(h):
                hits = 0
                for sy in range(SUPERSAMPLE):
                    ry = int(top + (y + (sy + 0.5) * step) / k)
                    for sx in range(SUPERSAMPLE):
                        rx = int(bx0 + (x + (sx + 0.5) * step - shift) / k)
                        if bx0 <= rx < bx1 and top <= ry < bottom:
                            hits += r.pixels[ry * r.width + rx] < 128
                cell = y * w + x
                predicted[cell] = max(predicted[cell], hits / SUPERSAMPLE**2)
    inter = sum(min(a, b) for a, b in zip(predicted, cover, strict=True))
    union = sum(max(a, b) for a, b in zip(predicted, cover, strict=True))
    return (inter / union if union else 0.0), bottom - top, tracking / k


WEIGHTS = {"Medium": 500, "Demi Bold": 600, "SemiBold": 600, "Semibold": 600, "Bold": 700,
           "Heavy": 800, "Black": 900, "ExtraBlack": 950}  # fmt: skip


def css_font(name: str) -> tuple[str, int]:
    """Pure: a candidate's name ("Helvetica Neue Bold") → CSS family and weight."""
    for word, weight in sorted(WEIGHTS.items(), key=lambda kv: -len(kv[0])):
        if name.endswith(" " + word):
            return name[: -len(word) - 1], weight
    return name, 400


def match_fonts(
    refs: list[RefText], coverage: list[list[float]], cfg: dict[str, Any], nearest: bool = False
) -> list[FontMatch | None]:
    """Nearest candidate per text, or None when no candidate fits (`nearest`: the best one
    whatever its score). `coverage[i]` is text i's ink box as coverage 0-1 (row-major)."""
    # one line per text; spaces are dropped because the box file has no entry for them
    # letters and digits only: the box file splits or merges punctuation differently per
    # font, which used to drop the font for any line with an apostrophe or comma
    lines = ["".join(ch for ch in r.text if ch.isalnum()) for r in refs]
    if not refs or not all(lines):
        return [None] * len(refs)
    # Each text is bracketed by "H" and a last line holds "HH". H is symmetric (equal side
    # bearings) in practically every Latin font, so its advance (from "HH") gives where each
    # text's layout box starts and ends; the line pitch and the first baseline (the page has
    # no margin, so the first line's top is row 0) give the font's ascent and descent.
    bracketed = [f"H{line}H" for line in lines] + ["HH"]
    em = cfg["font_render_ptsize"] * cfg["font_render_dpi"] / 72

    def fit_family(family: str) -> list[FontMatch] | None:
        """The family's fit to every text. Scored where it is rendered, so only the pages
        being worked on are held: a page of eight long lines is tens of MB, per candidate."""
        render = _render(bracketed, family, cfg)
        if render is None or len(render.boxes) != sum(len(b) for b in bracketed):
            return None  # not installed, or the renderer split characters differently
        boxes = [_tight(render, b) for b in render.boxes]
        h1, h2 = boxes[-2:]
        advance = h2[0] - h1[0]
        side = (advance - (h1[2] - h1[0])) / 2  # H's side bearing
        ascent = boxes[0][3]  # baseline of line 1 (H sits on it)
        pitch = boxes[len(lines[0]) + 2][1] - boxes[0][1] if len(lines) > 1 else 0
        descent = pitch - ascent if pitch else em - ascent
        start, fit = 0, []
        for i, line in enumerate(lines):
            left_h, *inner, right_h = boxes[start : start + len(line) + 2]
            start += len(line) + 2
            score, ink_px, tracking_px = _score(render, inner, refs[i], coverage[i])
            # layout box (CSS, line-height 1) centre minus ink centre, in render px
            lsb = inner[0][0] - (left_h[0] - side + advance)
            rsb = (right_h[0] - side) - inner[-1][2]
            baseline = left_h[3]
            ink_mid = (min(b[1] for b in inner) + max(b[3] for b in inner)) / 2
            box_mid = baseline - (ascent - descent) / 2
            fit.append(
                FontMatch(
                    family, round(score, 3), ink_px / em, tracking_px / em,
                    (rsb - lsb) / 2 / em, (box_mid - ink_mid) / em,
                )
            )  # fmt: skip
        return fit

    candidates: list[str] = cfg["font_candidates"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        fitted = list(pool.map(fit_family, candidates))
    # family → its fit to every text
    fits = {f: fit for f, fit in zip(candidates, fitted, strict=True) if fit is not None}
    if not fits:
        return [None] * len(refs)
    # Small text has too few pixels to tell families apart (on the benchmark, 13 px tall
    # words scored 0.4-0.6 for every family, with no consistent winner). It takes the family
    # that fits the whole Reel best, weighting each text by its area: a Reel rarely mixes
    # families, and its large text carries the evidence.
    area = [(r.x1 - r.x0) * (r.y1 - r.y0) for r in refs]

    def overall_score(family: str) -> float:
        return sum(m.score * a for m, a in zip(fits[family], area, strict=True)) / sum(area)

    overall = max(fits, key=overall_score)
    out: list[FontMatch | None] = []
    for i, ref in enumerate(refs):
        if ref.y1 - ref.y0 >= cfg["font_min_height_px"]:
            match = max((fit[i] for fit in fits.values()), key=lambda m: m.score)
            out.append(match if nearest or match.score >= cfg["font_min_score"] else None)
        else:  # its own score is unreliable, so the Reel-wide score is what must pass
            fits_reel = nearest or overall_score(overall) >= cfg["font_min_score"]
            out.append(fits[overall][i] if fits_reel else None)
    return out
