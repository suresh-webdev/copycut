"""Text drawn over moving footage (titles, corner labels, captions on full-frame Reels).

`run.measure_text` only finds text on a bare dark background. Over footage, text is what keeps
its vertical strokes in place for a while as the picture behind it changes:
1. On a grey proxy, the horizontal gradient (|gx|: glyph stems, not the band's horizontal
   edges) that stays above `edge` for `window_ms`, where the surroundings changed.
2. Cells of the proxy grid with enough such pixels, linked in (x, y, time): each linked piece
   is one text, its time range the windows it was seen in. Thin pieces (a strip's vertical
   edge, grid lines) are dropped.
3. At full resolution, the box's pixels that hold still over the text's frames make a
   text-only frame (glyph colour on black). That frame goes through the same steps as text on
   a bare background: `text.find_groups` (lines, colour), OCR, nearest font, size.
"""

from __future__ import annotations

import subprocess
import threading
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import torch
import torch.nn.functional as F

from . import text
from .fonts import RefText, css_font, match_fonts
from .signatures import grey_proxy

TIMEOUT_S = 600
LUMA = torch.tensor([0.299, 0.587, 0.114])  # RGB → luma, one rule for every step
# Values (frames x pixels x channels) worked on at once: per-pixel and per-frame steps give the
# same result a piece at a time, and whole they cost several float copies of a full-size box
# over the Reel (v2's heading: 3.7 GB in `held_frame`, 2.8 GB in `text_states`).
VALUES_AT_ONCE = 1 << 24
WINDOWS_AT_ONCE = 48  # memory only: the result does not depend on it


@dataclass(frozen=True)
class Track:
    """One text seen over footage: proxy-cell box and frame range [start, end)."""

    cx0: int
    cy0: int
    cx1: int
    cy1: int
    start: int
    end: int


def stable_cells(grey: torch.Tensor, window: int, cfg: dict[str, Any]) -> torch.Tensor:
    """(windows, rows, cols) bool: cells holding still vertical strokes over a changing
    picture, for each window of `window` frames starting at that frame."""
    # A window only reads its own frames, so the Reel is done a stretch at a time: whole, the
    # float copies of a 22 s portrait Reel reached 10 GB.
    last = max(1, grey.shape[0] - window + 1)
    return torch.cat([
        _stable_cells(grey[a : a + WINDOWS_AT_ONCE + window - 1], window, cfg)
        for a in range(0, last, WINDOWS_AT_ONCE)
    ])  # fmt: skip


def _stable_cells(grey: torch.Tensor, window: int, cfg: dict[str, Any]) -> torch.Tensor:
    g = grey.float().unsqueeze(1)
    kx = torch.tensor([[[[-1.0, 0, 1], [-2, 0, 2], [-1, 0, 1]]]])
    gx = F.conv2d(g, kx, padding=1).abs()  # n,1,H,W
    held = -F.max_pool3d(-gx.permute(1, 0, 2, 3).unsqueeze(0), (window, 1, 1), stride=1)[0, 0]
    change = (g[window - 1 :, 0] - g[: g.shape[0] - window + 1, 0]).abs()
    around = F.avg_pool2d(change.unsqueeze(1), 15, stride=1, padding=7)[:, 0]
    pix = (held > cfg["edge"]) & (around > cfg["change"])
    c = cfg["cell_px"]
    rows, cols = pix.shape[1] // c, pix.shape[2] // c
    share = F.avg_pool2d(pix[:, : rows * c, : cols * c].float().unsqueeze(1), c)[:, 0]
    cells: torch.Tensor = share > cfg["cell_share"]
    return cells


def link_tracks(cells: torch.Tensor, window: int, cfg: dict[str, Any]) -> list[Track]:
    """Pure: 3-D linked pieces of `cells` (6-neighbourhood in x, y, time) → tracks."""
    on = {tuple(int(v) for v in idx) for idx in cells.nonzero()}
    tracks: list[Track] = []
    while on:
        seed = on.pop()
        stack, piece = [seed], [seed]
        while stack:
            t, y, x = stack.pop()
            for n in ((t - 1, y, x), (t + 1, y, x), (t, y - 1, x), (t, y + 1, x),
                      (t, y, x - 1), (t, y, x + 1)):  # fmt: skip
                if n in on:
                    on.remove(n)
                    stack.append(n)
                    piece.append(n)
        ts, ys, xs = zip(*piece, strict=True)
        w, h, frames = max(xs) - min(xs) + 1, max(ys) - min(ys) + 1, max(ts) - min(ts) + 1
        if w < cfg["min_cells_wide"] or w < cfg["min_aspect"] * h or frames < cfg["min_windows"]:
            continue  # text lines are wide; footage that held still is any shape
        tracks.append(Track(min(xs), min(ys), max(xs) + 1, max(ys) + 1, min(ts),
                            max(ts) + window))  # fmt: skip
    return sorted(tracks, key=lambda tr: (tr.start, tr.cy0, tr.cx0))


def _raw_frames(cmd: list[str], frame_bytes: int) -> torch.Tensor:
    """ffmpeg's raw output as (whole frames, frame_bytes) uint8, read straight into the one
    buffer the tensor keeps: captured whole and then copied, a box held three times its size."""
    buf = bytearray()
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        timer = threading.Timer(TIMEOUT_S, proc.kill)
        timer.start()
        try:
            while proc.stdout is not None and (chunk := proc.stdout.read(1 << 22)):
                buf += chunk
        finally:
            timer.cancel()
    if proc.returncode:
        raise subprocess.CalledProcessError(proc.returncode, cmd[0])
    del buf[len(buf) // frame_bytes * frame_bytes :]
    return torch.frombuffer(buf, dtype=torch.uint8).view(-1, frame_bytes)


def _crop_frames(
    src: Path,
    box: tuple[int, int, int, int],
    start: int,
    end: int,
    fps: int,
    size: tuple[int, int] | None = None,
) -> torch.Tensor:
    """(frames, h, w, 3) uint8 full-resolution crop of frames [start, end) (accurate seek).
    RGB before the crop: cropping 4:2:0 video rounds an odd width or offset to an even one."""
    x, y, w, h = box
    filters = f"format=rgb24,crop={w}:{h}:{x}:{y}"
    if size is not None:
        w, h = size
        filters += f",scale={w}:{h}:flags=area"
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{start / fps:.4f}", "-i", str(src),
           "-frames:v", str(end - start), "-vf", filters,
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]  # fmt: skip
    return _raw_frames(cmd, w * h * 3).view(-1, h, w, 3)


def held_frame(crops: torch.Tensor, tolerance: float, share: float) -> bytes:
    """Pure: packed RGB where pixels that stay within `tolerance` (luma) of their median in at
    least `share` of the frames keep their median colour, and everything else is black: a
    text-only frame for `text.find_groups`. A share, not every frame: text often appears a
    little after its track starts and is smeared by the transition at its end."""
    held = torch.empty(crops.shape[1:], dtype=torch.uint8)
    rows = max(1, VALUES_AT_ONCE // max(1, crops.shape[0] * crops.shape[2] * 3))
    for y in range(0, crops.shape[1], rows):
        part = crops[:, y : y + rows]
        luma = part.float() @ LUMA
        near = (luma - luma.median(dim=0).values).abs().lt(tolerance)
        steady = near.float().mean(dim=0) >= share
        held[y : y + rows] = part.median(dim=0).values * steady.unsqueeze(-1)
    return bytes(held.flatten().tolist())


def line_masks(held: bytes, width: int, height: int, cfg: dict[str, Any]) -> list[bytes]:
    """Pure: the held crop split into one crop per text line (others blacked out).

    Lines are found from connected shapes, not blank rows: a descender (the g of "Village")
    can reach the next line's top, leaving no blank row between them. Shapes are linked on a
    grid `link_px` coarse, widened along the row so a word's letters join; shapes whose rows
    core rows (ascenders and descenders
    left out) overlap by half the shorter one are one line."""
    rgb = torch.frombuffer(bytearray(held), dtype=torch.uint8).view(height, width, 3)
    ink = rgb.amax(dim=-1) > cfg["ink_luma"]  # strongest channel, as `text.find_groups`
    k = cfg["link_px"]
    coarse = F.max_pool2d(ink.float()[None, None], k, ceil_mode=True)
    coarse = F.max_pool2d(coarse, (1, 2 * cfg["link_cells"] + 1), stride=1,
                          padding=(0, cfg["link_cells"]))[0, 0] > 0  # fmt: skip
    rows, cols = coarse.shape
    label = torch.where(coarse, torch.arange(1, rows * cols + 1).view(rows, cols).float(), 0.0)
    while True:  # every cell takes the largest label among its linked neighbours
        grown = F.max_pool2d(label[None, None], 3, stride=1, padding=1)[0, 0] * coarse
        if torch.equal(grown, label):
            break
        label = grown
    spans: list[tuple[int, int, set[float]]] = []  # (row0, row1, labels) per line
    for value in sorted(set(label[coarse].tolist())):
        # the shape's core rows: ascenders and descenders (a g reaching the next line) are
        # thinner than the letters' body and do not decide its line
        per_row = (label == value).sum(dim=1)
        if int(per_row.sum()) < cfg["min_shape_cells"]:
            continue  # a speck of footage that happened to hold still
        core = (per_row >= cfg["core_share"] * per_row.max()).nonzero()[:, 0]
        r0, r1 = int(core.min()), int(core.max()) + 1
        for n, (a, b, labels) in enumerate(spans):
            if min(b, r1) - max(a, r0) >= 0.5 * min(b - a, r1 - r0):
                spans[n] = (min(a, r0), max(b, r1), labels | {value})
                break
        else:
            spans.append((r0, r1, {value}))
    out = []
    for _, _, labels in sorted(spans):
        keep = torch.isin(label, torch.tensor(sorted(labels)))
        full = keep.repeat_interleave(k, 0).repeat_interleave(k, 1)[:height, :width]
        out.append(bytes((rgb * full.unsqueeze(-1)).flatten().tolist()))
    return out


def ocr_words(tsv: str) -> tuple[str, float] | None:
    """Pure: (line, mean word confidence) from a Tesseract TSV page; None when nothing was
    read, the line is mostly marks (texture read as text) or one character."""
    words, confs = [], []
    for row in tsv.splitlines()[1:]:
        cols = row.split("\t")
        if len(cols) < 12 or not cols[11].strip() or float(cols[10]) < 0:
            continue
        words.append(cols[11].strip())
        confs.append(float(cols[10]))
    line = "".join(words)
    alnum = sum(ch.isalnum() for ch in line)
    if not words or alnum < 0.7 * len(line):
        return None
    if alnum < 2:  # one character, as `text.sure_words`: a plate or logo held in frame (v23)
        return None
    return text.clean_ocr(" ".join(words)), sum(confs) / len(confs)


def _ocr(
    held: bytes, width: int, height: int, group: text.TextGroup, cfg: dict[str, Any]
) -> tuple[str, float] | None:
    """OCR one line of a held crop, inverted (dark on light). Tesseract reads best at a certain
    glyph size, so each of `ocr_scales` is tried and the most confident reading kept; None when
    even that is below `min_conf` (footage that only looks like text)."""
    pad = 6
    x, y = max(0, group.x0 - pad), max(0, group.y0 - pad)
    w, h = (
        min(width - x, group.x1 - group.x0 + 2 * pad),
        min(height - y, group.y1 - group.y0 + 2 * pad),
    )
    best: tuple[str, float] | None = None
    for scale in cfg["ocr_scales"]:
        png = subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
             "-s", f"{width}x{height}", "-i", "-",
             "-vf", f"crop={w}:{h}:{x}:{y},scale=iw*{scale}:ih*{scale}:flags=lanczos,negate",
             "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-"],
            input=held, capture_output=True, check=True, timeout=TIMEOUT_S,
        ).stdout  # fmt: skip
        out = subprocess.run(
            ["tesseract", "stdin", "stdout", "--psm", "7", "-l", "eng", "tsv"],
            input=png, capture_output=True, check=False, timeout=TIMEOUT_S,
        )  # fmt: skip
        read = ocr_words(out.stdout.decode("utf-8", "replace"))
        if read is not None and (best is None or read[1] > best[1]):
            best = read
    if best is None:
        return None
    # small text gives OCR little to go on, and footage texture reads as short words: either
    # needs a sure reading ("EP 4" is real; "ee" on leaves is not)
    small = group.y1 - group.y0 < cfg["small_text_px"]
    small = small or not any(sum(ch.isalpha() for ch in w) >= 3 for w in best[0].split())
    return best if best[1] >= (cfg["small_text_conf"] if small else cfg["min_conf"]) else None


@dataclass(frozen=True)
class Found:
    """One line of text over footage. `group` is in FULL-frame pixels; `local` is the same
    group inside `held` (the text-only crop, `crop_w` wide) whose top-left is `group - local`."""

    group: text.TextGroup
    local: text.TextGroup
    words: str
    start: int
    end: int
    held: bytes
    crop_w: int
    conf: float  # mean OCR word confidence of `words`


def find_overlay_text(
    src: Path, width: int, height: int, fps: int, cfg: dict[str, Any], cfg_text: dict[str, Any]
) -> list[Found]:
    grey = grey_proxy(src, width, height, cfg["proxy_width"])
    window = max(2, round(cfg["window_ms"] * fps / 1000))
    tracks = link_tracks(stable_cells(grey, window, cfg), window, cfg)
    c = cfg["cell_px"] * width / grey.shape[2]
    pad = round(c) + cfg["pad_px"]  # a cell: the grid can clip a line
    found = []
    for tr in tracks:
        x0, y0 = max(0, int(tr.cx0 * c) - pad), max(0, int(tr.cy0 * c) - pad)
        x1, y1 = min(width, int(tr.cx1 * c) + pad), min(height, int(tr.cy1 * c) + pad)
        crops = _crop_frames(src, (x0, y0, x1 - x0, y1 - y0), tr.start, tr.end, fps)
        if crops.shape[0] < 2:
            continue
        held = held_frame(crops, cfg["still_tolerance"], cfg["still_share"])
        w, h = x1 - x0, y1 - y0
        for line in line_masks(held, w, h, {**cfg, "ink_luma": cfg_text["ink_luma"]}):
            for g in text.find_groups(line, w, h, cfg_text, height):
                if min(g.x1 - g.x0, g.y1 - g.y0) < cfg["min_line_px"]:
                    continue  # a sliver: no readable text is this thin
                read = _ocr(line, w, h, g, cfg)
                if read is None:
                    continue  # not readable as text: footage that held still
                full = text.TextGroup(
                    g.x0 + x0, g.y0 + y0, g.x1 + x0, g.y1 + y0, g.glyph_gaps, g.colour
                )
                found.append(Found(full, g, read[0], tr.start, tr.end, line, w, read[1]))
    return follow(src, found, fps, cfg, cfg_text["ink_luma"])


def _inside(a: text.TextGroup, b: text.TextGroup) -> float:
    """Share of a's box that lies inside b's box."""
    ix = max(0, min(a.x1, b.x1) - max(a.x0, b.x0))
    iy = max(0, min(a.y1, b.y1) - max(a.y0, b.y0))
    return ix * iy / max(1, (a.x1 - a.x0) * (a.y1 - a.y0))


def _same_words(a: str, b: str) -> bool:
    """One reading is (mostly) part of the other: "The Pe" of "The People of ..."."""
    x, y = sorted((a.lower().replace(" ", ""), b.lower().replace(" ", "")), key=len)
    blocks = SequenceMatcher(None, x, y).get_matching_blocks()
    return sum(m.size for m in blocks) >= 0.6 * len(x)


def _same_text(a: Found, b: Found) -> bool:
    """Two followed readings of one text: they overlap in time and either sit at the same place
    for most of their time (two texts cannot fill one place at once: a second, worse reading
    of a corner label) or one is a part of the other (a heading also caught as "The Pe")."""
    overlap = min(a.end, b.end) - max(a.start, b.start)
    if overlap <= 0:
        return False
    place = max(_inside(a.group, b.group), _inside(b.group, a.group))
    if place >= 0.5 and overlap >= 0.5 * min(a.end - a.start, b.end - b.start):
        return True
    return place >= 0.7 and _same_words(a.words, b.words)


def _reading_score(f: Found) -> tuple[float, int]:
    """Confidence x letters read: a fragment ("The Pe") can be read more surely than its whole
    line, but says less. Ties: the bigger box."""
    return f.conf * sum(ch.isalnum() for ch in f.words), (f.group.x1 - f.group.x0) * f.group.height


def distinct(found: list[Found]) -> list[Found]:
    """Pure: one entry per text on screen (see `_same_text`). The best reading is kept (see
    `_reading_score`), over both time ranges. Different words one after another at
    one place stay apart, and so do the same words at different times."""
    kept: list[Found] = []
    for f in sorted(found, key=_reading_score, reverse=True):
        for n, k in enumerate(kept):
            if _same_text(f, k):
                kept[n] = Found(k.group, k.local, k.words, min(k.start, f.start),
                                max(k.end, f.end), k.held, k.crop_w, k.conf)  # fmt: skip
                break
        else:
            kept.append(f)
    kept.sort(key=lambda f: (f.start, f.group.y0))
    # a merge can make an entry overlap ones kept before it: repeat until nothing changes
    return kept if len(kept) == len(found) else distinct(kept)


def text_states(
    rgb: torch.Tensor, glyph: torch.Tensor, ink: torch.Tensor, cfg: dict[str, Any]
) -> list[int]:
    """Pure: per frame of `rgb` (frames, h, w, 3) over a text's box, 1 = the text is there (its
    glyph pixels show its colour `ink` and the rest of the box does not), 0 = it is not (its
    glyph pixels do not), -1 = no evidence (footage of the text's colour hides it). Colour,
    not brightness: dark red text has the brightness of any mid-dark footage."""
    ons, offs = [], []
    step = max(1, VALUES_AT_ONCE // max(1, glyph.numel() * 3))
    for a in range(0, max(1, rgb.shape[0]), step):
        near = (rgb[a : a + step].float() - ink).abs().amax(dim=-1) < cfg["follow_tolerance"]
        ons.append(near[:, glyph].float().mean(dim=1))
        offs.append(near[:, ~glyph].float().mean(dim=1))
    on = torch.cat(ons)
    off = torch.cat(offs) if bool((~glyph).any()) else torch.zeros_like(on)
    states = []
    for a, b in zip(on.tolist(), off.tolist(), strict=True):
        if a >= cfg["follow_on"] and b < cfg["follow_on"]:
            states.append(1)
        elif a < cfg["follow_off"]:
            states.append(0)
        else:
            states.append(-1)
    return states


def spans(states: list[int], bridge: int, min_frames: int) -> list[tuple[int, int]]:
    """Pure: [start, end) runs where the text is there. Runs are joined across frames without
    evidence and across gaps of at most `bridge` frames; runs shorter than `min_frames` go."""
    runs: list[tuple[int, int]] = []
    for f, st in enumerate(states):
        if st != 1:
            continue
        if runs and (f - runs[-1][1] <= bridge or all(x == -1 for x in states[runs[-1][1] : f])):
            runs[-1] = (runs[-1][0], f + 1)
        else:
            runs.append((f, f + 1))
    return [r for r in runs if r[1] - r[0] >= min_frames]


def _rgb_crop(src: Path, box: tuple[int, int, int, int]) -> torch.Tensor:
    """(frames, h, w, 3) uint8 RGB of a box over the whole Reel (RGB before the crop: see
    `_crop_frames`)."""
    x, y, w, h = box
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-i", str(src), "-vf",
           f"format=rgb24,crop={w}:{h}:{x}:{y}", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-"]  # fmt: skip
    return _raw_frames(cmd, w * h * 3).view(-1, h, w, 3)


def follow(
    src: Path, found: list[Found], fps: int, cfg: dict[str, Any], ink_luma: int
) -> list[Found]:
    """Each distinct text followed through the whole Reel by its own glyphs: one entry per span."""
    out = []
    for f in found:
        g, loc = f.group, f.local
        rgb = torch.frombuffer(bytearray(f.held), dtype=torch.uint8).view(-1, f.crop_w, 3)
        box_rgb = rgb[loc.y0 : loc.y1, loc.x0 : loc.x1].float()
        ink = box_rgb[box_rgb.amax(dim=-1) > ink_luma].median(dim=0).values  # the fill colour
        # the glyph fill only: steady footage and soft glyph edges are not the text
        glyph = (box_rgb - ink).abs().amax(dim=-1) < cfg["follow_tolerance"]
        frames = _rgb_crop(src, (g.x0, g.y0, g.x1 - g.x0, g.y1 - g.y0))
        bridge = round(cfg["bridge_ms"] * fps / 1000)
        min_frames = round(cfg["min_text_ms"] * fps / 1000)
        for start, end in spans(text_states(frames, glyph, ink, cfg), bridge, min_frames):
            out.append(Found(g, loc, f.words, start, end, f.held, f.crop_w, f.conf))
    return distinct(out)


def overlay_text_layers(
    src: Path, width: int, height: int, fps: int, cfg: dict[str, Any],
    cfg_text: dict[str, Any], first_number: int,
) -> list[dict[str, Any]]:  # fmt: skip
    """Text layers for every text over footage. Animation is not measured yet: in/out `none`."""
    from .build import ms
    from .run import _anchor  # the bare-background path's own helper

    found = find_overlay_text(src, width, height, fps, cfg, cfg_text)
    fonts = match_fonts(
        [RefText(f.words, f.group.x0, f.group.y0, f.group.x1, f.group.y1) for f in found],
        [text.ink_coverage(f.held, f.crop_w, f.local) for f in found],
        cfg_text,
        # the held crop keeps some glow and blur of the footage, so even the right family
        # scores ~0.4: the nearest one still gives the size, position and look
        nearest=True,
    )
    layers = []
    for n, (f, font) in enumerate(zip(found, fonts, strict=True)):
        size_rel, spacing = text.style_of(f.group, height, cfg_text, font)
        family, weight = css_font(font.family) if font else (cfg_text["default_font"], 400)
        layers.append({
            "id": f"text_{first_number + n}", "type": "text",
            "startMs": ms(f.start, fps), "endMs": ms(f.end, fps), "zIndex": 10,
            "text": f.words, "editable": True, "position": _anchor(f.group, font, width, height),
            "style": {"fontFamily": family, "weight": weight, "sizeRel": size_rel,
                      "color": f.group.colour, "letterSpacing": spacing, "align": "center"},
            "animation": {"in": "none", "out": "none", "durationMs": 0},
        })  # fmt: skip
    return layers
