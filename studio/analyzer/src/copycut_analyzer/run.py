"""Reference Reel → template JSON.

    python -m copycut_analyzer.run --reel FILE [--out DIR] [--id NAME]

Supported family today: footage in a band on a plain dark background, hard cuts, regions that
pop in side by side, text shown at least once on the bare background. Anything else is either
reported in the template's warnings or not detected (see studio/analyzer/CLAUDE.md).

Messages carry counts only, never file names or text content.
"""

from __future__ import annotations

import argparse
import functools
import itertools
import json
import tempfile
import time
from pathlib import Path
from typing import Any

import torch

from copycut_media import MediaLimits
from copycut_schema import validate_project
from copycut_schema.presets import expand_presets

from . import (
    audio,
    cutouts,
    cuts,
    effects,
    endings,
    film_burn,
    florence_text,
    grid,
    insets,
    layout,
    mono,
    overlay_text,
    panel_intro,
    profiles,
    signatures,
    smears,
    spurious,
    strip_runs,
    text,
    transitions,
    wipe_bands,
)
from .build import Measured, add_warm_flashes, build_template, footage_box, ms
from .config import AnalyzerConfig
from .fonts import FontMatch, RefText, css_font, match_fonts
from .ingest import ingest, reference_for_analysis
from .reference_layouts import apply_reference_layout

REPO = Path(__file__).resolve().parents[4]
MASK_PAD = 12


def _clip_segments(episodes: list[tuple[int, int]], cut_frames: list[int]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for start, end in episodes:
        marks = [start, *[c for c in cut_frames if start < c < end], end]
        out.extend(itertools.pairwise(marks))
    return out


def _dilate(mask: list[bool], width: int, height: int, radius: int) -> list[bool]:
    out = [False] * len(mask)
    for y in range(height):
        for x in range(width):
            if mask[y * width + x]:
                for yy in range(max(0, y - radius), min(height, y + radius + 1)):
                    row = yy * width
                    for xx in range(max(0, x - radius), min(width, x + radius + 1)):
                        out[row + xx] = True
    return out


def _follow_group(
    src: Path, rgb: bytes, group: text.TextGroup, width: int, height: int, frames: int,
    cfg: dict[str, Any],
) -> tuple[list[float], list[float], list[float]]:  # fmt: skip
    """Per frame for one text group: brightness under its glyph mask, brightness of the ring
    just around the glyphs, and share of its box carrying any visible ink."""
    # even sides and offsets: ffmpeg crops 4:2:0 video on even pixels only
    x0, y0 = max(0, group.x0 - MASK_PAD) // 2 * 2, max(0, group.y0 - MASK_PAD) // 2 * 2
    x1 = min(width // 2 * 2, x0 + (group.x1 + MASK_PAD - x0 + 1) // 2 * 2)
    y1 = min(height // 2 * 2, y0 + (group.y1 + MASK_PAD - y0 + 1) // 2 * 2)
    box = profiles.Box(x0, y0, x1 - x0, y1 - y0)
    ink = [
        (299 * rgb[i] + 587 * rgb[i + 1] + 114 * rgb[i + 2]) // 1000 > cfg["ink_luma"]
        for y in range(y0, y1)
        for i in range((y * width + x0) * 3, (y * width + x1) * 3, 3)
    ]
    near = _dilate(ink, box.w, box.h, 1)
    far = _dilate(ink, box.w, box.h, 5)
    ring = [f and not n for f, n in zip(far, near, strict=True)]
    area = box.w * box.h
    with tempfile.TemporaryDirectory() as tmp:
        inside_pgm, ring_pgm = Path(tmp) / "inside.pgm", Path(tmp) / "ring.pgm"
        profiles.write_pgm(inside_pgm, box.w, box.h, bytes(255 if v else 0 for v in ink))
        profiles.write_pgm(ring_pgm, box.w, box.h, bytes(255 if v else 0 for v in ring))
        inside = [v * area / max(1, sum(ink)) for v in profiles.masked_mean(src, box, inside_pgm)]
        around = [v * area / max(1, sum(ring)) for v in profiles.masked_mean(src, box, ring_pgm)]
    visible = [b / 255 for b in profiles.lit_share(src, box, cfg["appear_luma"])]
    return inside[:frames], around[:frames], visible[:frames]


def _text_timing(
    alone: list[bool], last_alone: int, inside: list[float], around: list[float],
    visible: list[float], cfg: dict[str, Any],
) -> tuple[int, int, int, int]:  # fmt: skip
    """(first frame, end frame, frames fading in, frames fading out) of one text group.

    Start: walk back over the bare-background frames while the group's box still shows ink.
    End: follow the glyphs over footage: bright under the glyph mask and clearly brighter
    than the ring around it means the text is still on screen. Frames where the footage
    around the glyphs is as bright as they are say nothing and are skipped. A fade-out is the run of
    frames after that where the glyphs are still brighter than their ring and keep dimming.
    """
    settled = visible[last_alone]
    start = last_alone
    while start > 0 and alone[start - 1] and visible[start - 1] >= cfg["appear_share"] * settled:
        start -= 1
    reference = inside[last_alone]
    fade_in = 0
    while start + fade_in < last_alone and inside[start + fade_in] < 0.9 * reference:
        fade_in += 1
    end, misses = last_alone + 1, 0
    for f in range(last_alone + 1, len(inside)):
        if around[f] >= 0.8 * reference:
            continue  # footage as bright as the glyphs hides them: no evidence either way
        contrast = inside[f] - around[f]
        present = inside[f] >= 0.8 * reference and contrast >= cfg["present_contrast"]
        misses = 0 if present else misses + 1
        if present:
            end = f + 1
        elif misses > 2:
            break
    fade_out, last = 0, inside[end - 1] - around[end - 1]
    while end + fade_out < len(inside):
        contrast = inside[end + fade_out] - around[end + fade_out]
        if not 0 < contrast < last:
            break
        fade_out, last = fade_out + 1, contrast
    return start, end, fade_in, fade_out


def _anchor(
    group: text.TextGroup, font: FontMatch | None, width: int, height: int
) -> dict[str, float]:
    """`position` of a text: the centre of the renderer's layout box. That is the ink centre
    moved by the matched font's side bearings and ascent/descent (e.g. a trailing L leaves
    empty room on the right of the box); without a font, the ink centre itself."""
    x, y = (group.x0 + group.x1) / 2, (group.y0 + group.y1) / 2
    if font is not None:
        size_px = group.height / font.ink_height_em
        x, y = x + font.box_dx_em * size_px, y + font.box_dy_em * size_px
    return {"x": round(x / width, 4), "y": round(y / height, 4)}


def measure_text(
    src: Path, m_band: list[layout.Band | None], width: int, height: int, fps: int,
    occupancy: list[bytes], cfg: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:  # fmt: skip
    """Text layers (and warnings) from a text-only frame, each timed by following its glyphs."""
    alone = [m_band[i] is None and any(occupancy[i]) for i in range(len(occupancy))]
    # the last frame of the first text-only run that holds text (a fade in from black also
    # reads as "text only" but is empty: v3 frames 10-17, its title is on black at 93)
    groups: list[text.TextGroup] = []
    f = last_alone = 0
    while not groups and True in alone[f:]:
        last_alone = alone.index(True, f)
        while last_alone + 1 < len(alone) and alone[last_alone + 1]:
            last_alone += 1
        rgb = profiles.frame_rgb(src, last_alone, width, height)
        groups = text.find_groups(rgb, width, height, cfg)
        f = last_alone + 1
    words, groups, unread = text.read_groups(src, last_alone, groups, cfg["read_conf"])
    if not groups:
        return [], unread
    fonts = match_fonts(
        [RefText(w, g.x0, g.y0, g.x1, g.y1) for w, g in zip(words, groups, strict=True)],
        [text.ink_coverage(rgb, width, g) for g in groups],
        cfg,
    )

    layers: list[dict[str, Any]] = []
    for number, (group, word, font) in enumerate(zip(groups, words, fonts, strict=True), start=1):
        inside, around, visible = _follow_group(src, rgb, group, width, height, len(occupancy), cfg)
        start, end, fade_in, fade_out = _text_timing(
            alone, last_alone, inside, around, visible, cfg
        )
        size_rel, spacing = text.style_of(group, height, cfg, font)
        # A group whose pixels keep changing while its brightness does not ramp is decoding
        # (scramble); a steady brightness ramp is a fade.
        gbox = profiles.Box(group.x0, group.y0, group.x1 - group.x0, group.y1 - group.y0)
        changed = [
            sum(c) / 255 / len(c) for c in profiles.change_columns(src, gbox, 60, len(occupancy))
        ]
        active = [
            f for f in range(start + 1, last_alone + 1) if changed[f] > cfg["scramble_change"]
        ]
        ramp = inside[start : start + fade_in + 1]
        fading_in = fade_in >= cfg["fade_min_frames"] and all(
            b >= a for a, b in itertools.pairwise(ramp)
        )
        animation: dict[str, Any] = {"in": "none", "out": "none", "durationMs": 0}
        if fading_in:
            animation.update(
                {"in": "fade", "durationMs": ms(start + fade_in, fps) - ms(start, fps)}
            )
        elif len(active) >= 3:
            animation.update({"in": "scramble", "durationMs": ms(active[-1], fps) - ms(start, fps)})
        if fade_out >= cfg["fade_min_frames"]:
            # the schema has one duration for both ends; keep the longer measured one
            out_ms = ms(end + fade_out, fps) - ms(end, fps)
            animation.update({"out": "fade", "durationMs": max(animation["durationMs"], out_ms)})
            end += fade_out
        layers.append(
            {
                "id": f"text_{number}",
                "type": "text",
                "startMs": ms(start, fps),
                "endMs": ms(end, fps),
                "zIndex": 10,
                "text": word,
                "editable": True,
                "position": _anchor(group, font, width, height),
                "style": {
                    "fontFamily": css_font(font.family)[0] if font else cfg["default_font"],
                    "weight": css_font(font.family)[1] if font else 400,
                    "sizeRel": size_rel,
                    "color": group.colour,
                    "letterSpacing": spacing,
                    "align": "center",
                },
                "animation": animation,
            }
        )
    return layers, unread


def _soft_transitions(
    src: Path, box: profiles.Box, band: list[layout.Band | None], episodes: list[tuple[int, int]],
    cut_frames: list[int], pops: list[cuts.Pop], width: int, cfg: dict[str, Any],
) -> dict[int, transitions.Soft]:  # fmt: skip
    """Soft transition per boundary, fitted on luma cells that show footage the whole time.

    Cells are limited to rows inside the band on every frame of the window (the band may be
    opening or closing) and, for a region pop, to the region's own columns. Each window stays
    between the neighbouring boundaries of the same clip sequence.
    """
    cols, rows = cfg["grid_cols"], cfg["grid_rows"]
    grids = profiles.luma_grid(src, box, cols, rows)
    marks = sorted({*cut_frames, *(p.frame for p in pops), *(f for ep in episodes for f in ep)})
    found: dict[int, transitions.Soft] = {}
    boundaries = [(f, 0, width) for f in cut_frames] + [(p.frame, p.x0, p.x1) for p in pops]
    for frame, x0, x1 in boundaries:
        first = max(m for m in marks if m < frame) if any(m < frame for m in marks) else 0
        last = min((m for m in marks if m > frame), default=len(grids))
        reach = cfg["max_side_frames"]
        span = [b for b in band[max(first, frame - reach - 1) : min(last, frame + reach + 1)]]
        if any(b is None for b in span):
            continue
        top = max(b[0] for b in span if b is not None) - box.y
        bottom = min(b[1] for b in span if b is not None) - box.y
        keep_rows = [
            r for r in range(rows) if r * box.h >= top * rows and (r + 1) * box.h <= bottom * rows
        ]
        keep_cols = [
            c for c in range(cols) if c * width >= x0 * cols and (c + 1) * width <= x1 * cols
        ]
        if len(keep_rows) * len(keep_cols) < cfg["min_cells"]:
            continue  # too little footage visible to tell a fade from a cut
        sub = [[g[r * cols + c] for r in keep_rows for c in keep_cols] for g in grids]
        soft = transitions.soft_transition(sub, frame, first, last, cfg)
        if soft is not None:
            found[frame] = soft
    return found


def _same_place_and_time(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Two text layers for one text: they overlap in time and their centres are within 2% of
    the frame (text over footage found again where the bare-background path already has it).
    Touching counts as overlapping: v3's title is over footage until the frame it goes bare."""
    dx = abs(a["position"]["x"] - b["position"]["x"])
    dy = abs(a["position"]["y"] - b["position"]["y"])
    overlap = bool(a["startMs"] <= b["endMs"] and b["startMs"] <= a["endMs"])
    return overlap and max(dx, dy) < 0.02


def _part_of(a: dict[str, Any], b: dict[str, Any], width: int, height: int) -> bool:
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


def analyze(src: Path, template_id: str, cfg: AnalyzerConfig) -> dict[str, Any]:
    # frame numbers are times only on the template's grid; a no-op when main() already did it
    with reference_for_analysis(src, cfg.ingest["max_drift_frames"]) as reference:
        return _analyze(reference, template_id, cfg)


def _analyze(src: Path, template_id: str, cfg: AnalyzerConfig) -> dict[str, Any]:
    info = ingest(src, MediaLimits.load())
    if not info.width or not info.height or not info.fps:
        raise SystemExit("reference has no usable video stream")
    width, height, fps = info.width, info.height, round(info.fps)

    occupancy = profiles.occupancy_rows(src, height, cfg.layout["background_luma"])
    if info.duration_ms:
        # decoding can add a frame past the end (v4: 306 for 12.2 s at 25 fps), and a template
        # longer than its video puts the last clip past the end of the footage
        occupancy = occupancy[: info.duration_ms * fps // 1000]
    raw_band = layout.bands(occupancy, cfg.layout["row_fill"])
    episodes = layout.episodes(raw_band, cfg.layout["min_episode_frames"])
    in_episode = [any(s <= f < e for s, e in episodes) for f in range(len(raw_band))]
    raw_band = [b if keep else None for b, keep in zip(raw_band, in_episode, strict=True)]

    n = len(raw_band)  # every per-frame decode is cut to the video's own length (see above)
    changed_rows = profiles.change_rows(src, height, cfg.cuts["pixel_change"], n)[:n]
    change = cuts.change_fraction(changed_rows, raw_band)
    fx = cfg.effects
    luma = torch.tensor(
        profiles.luma_grid(src, profiles.Box(0, 0, width, height), fx["grid_cols"], fx["grid_rows"])
    )
    alike = functools.partial(effects.likeness, luma)
    fade, raw_band = endings.hold_fade(raw_band, luma, cfg.layout)
    cut_frames = cuts.recovered_cuts(
        change, raw_band, cuts.full_cuts(change, raw_band, cfg.cuts), alike, cfg.cuts
    )
    cut_frames = spurious.motion_not_cuts(cut_frames, change, alike, cfg.cuts)
    band = layout.fix_dark_footage(
        raw_band, _clip_segments(episodes, cut_frames), cfg.layout["dark_fix_tolerance_px"],
        cfg.layout["still_edge_px"], cfg.layout["still_dark_fix_tolerance_px"],
    )  # fmt: skip
    band = endings.mirror_bars(band, raw_band, height, cfg.layout)

    top, bottom = footage_box(band)
    box = profiles.Box(0, top, width, bottom - top)
    changed_cols = profiles.change_columns(src, box, cfg.cuts["pixel_change"], len(band))[:n]
    pops = cuts.region_pops(changed_cols, band, box.h, set(cut_frames), cfg.regions)
    if pops:
        edges = profiles.edge_columns(src, box, cfg.regions["edge_gradient"])
        confirmed = []
        for pop in pops:
            episode_end = next(e for s, e in episodes if s <= pop.frame < e)
            end = next((c for c in cut_frames if c > pop.frame), episode_end)
            window = range(pop.frame, min(end, episode_end, pop.frame + cfg.regions["seam_frames"]))
            active_band = band[pop.frame]
            share = (active_band[1] - active_band[0]) / box.h if active_band else 0
            panel = cuts.confirm_panel(
                pop, edges, window, width, cfg.regions, changed_cols[pop.frame], share
            )
            if panel is not None:
                confirmed.append(panel)
        pops = spurious.layout_panels(confirmed, cut_frames, width, cfg.regions)
        panel_starts = {p.frame for p in confirmed}  # a dropped pop's frame is no cut either
        cut_frames = [c for c in cut_frames if c not in panel_starts]

    pcm, n_bands = profiles.decode_audio_bands(
        src, cfg.audio["sample_rate"], cfg.audio["band_edges_hz"]
    )
    bpm, beats = audio.analyze_audio(pcm, n_bands, cfg.audio["sample_rate"], cfg.audio)
    colour = profiles.mean_colour(src, box)
    burns = [
        burn
        for burn in film_burn.find_burns(colour, cut_frames, fps, cfg.transitions)
        if band[burn.start - 1] is not None and band[burn.end] is not None
    ]
    cut_frames = film_burn.compact_cuts(cut_frames, burns)
    pops = [pop for pop in pops if not any(b.start <= pop.frame < b.end for b in burns)]
    lit = torch.tensor(profiles.luma_grid(src, box, fx["grid_cols"], fx["grid_rows"])).view(
        -1, fx["grid_rows"], fx["grid_cols"]
    )  # the footage box: v18 flashes its band only
    flashes = [
        f
        for f in effects.white_flashes(lit, fx, fps)
        if not any(b.start < f.end and f.start < b.end for b in burns)  # a warm burn, not a flash
    ]
    cut_frames = effects.drop_flash_cuts(cut_frames, flashes, lit, fx["flash_same_shot"])
    windows, hidden = effects.invert_windows(
        luma, cut_frames, round(fx["invert_max_ms"] * fps / 1000), fx["invert_toggle"],
        fx["invert_cut_corr"],
    )  # fmt: skip
    held = {f for w in windows for f in range(w.start, w.end + 1)} | {p.frame for p in pops}
    cut_frames = effects.settled_cuts(luma, lit, sorted({*cut_frames, *hidden}), held, fx)
    cut_frames, pops = spurious.no_single_frames(
        cut_frames, pops, ((w.start, w.end) for w in windows)
    )
    soft = _soft_transitions(src, box, band, episodes, cut_frames, pops, width, cfg.transitions)
    texts, unread = measure_text(src, band, width, height, fps, occupancy, cfg.text)
    over = overlay_text.overlay_text_layers(
        src, width, height, fps, cfg.overlay_text, cfg.text, len(texts) + 1
    )
    for t in over:
        if any(_part_of(t, k, width, height) for k in texts):
            continue  # a letter of a text that is being drawn (Himachal's scrambling title)
        same = [k for k in texts if _same_place_and_time(t, k)]
        if not same:
            texts.append(t)
        for k in same:
            # read on the bare background (cleaner pixels), seen over footage for longer:
            # keep that reading and style, over both time ranges
            k["startMs"], k["endMs"] = min(k["startMs"], t["startMs"]), max(k["endMs"], t["endMs"])
    measured = Measured(
        width=width, height=height, fps=fps, frames=len(band), band=band, episodes=episodes,
        cuts=cut_frames, pops=pops, change=change, colour=colour,
        texts=texts,
        bpm=bpm, beats_ms=beats, soft=soft,
    )  # fmt: skip
    template = build_template(measured, template_id, cfg.layout, cfg.mood, cfg.audio)
    occupancy_cols = profiles.occupancy_columns(src, box, cfg.layout["background_luma"])
    endings.add_fade(template, fade, fps)
    template["warnings"] += unread
    layout.drop_lopsided_masks(template, cfg.layout["mask_off_centre"])
    layout.narrow_insets(template, occupancy_cols, band, (box.w, box.h), fps, cfg.layout)
    effects.add_flash_layers(template, flashes, fps, (box.y / height, box.h / height))
    effects.add_band_flash_layers(template, signatures.grey_proxy(src, width, height, 96), fps, fx)
    if windows:
        sharp = effects.sharpness(
            signatures.grey_proxy(src, width, height, cfg.overlay_text["proxy_width"])
        )
        effects.apply_flashes(template, windows, sharp, fps, fx)
    mosaic = grid.find_grid(src, width, height, fps, len(band), cfg.grid)
    if mosaic is not None:
        grey = signatures.grey_proxy(src, width, height, cfg.overlay_text["proxy_width"])
        found = grid.reveals(grid.tile_changes(grey, mosaic), cfg.grid)
        grid.apply_grid(template, mosaic, found, fps, collage_probe=grey)
    add_warm_flashes(template, episodes, measured.colour, fps, cfg.transitions)
    film_burn.add_burn_layers(template, burns, fps)
    if mosaic is None and any(b is None for b in band[:fps]):
        side = panel_intro.PROXY_SIDE
        intro = torch.tensor(profiles.luma_grid(src, profiles.Box(0, 0, width, height), side, side))
        panel_intro.apply_panel_intro(template, intro, cut_frames, fps)
    if mosaic is None and len(episodes) > 1:
        strip_proxy = signatures.grey_proxy(src, width, height, cfg.layout["strip_probe_width"])
        strip_runs.apply_runs(template, strip_runs.detect_runs(strip_proxy, fps, cfg.layout), fps)
        wipe_bands.apply(template, strip_proxy, fps, cfg.layout)
    if mosaic is None:  # a mosaic's tiles are grid.py's
        insets.apply_insets(template, src, width, height, fps, flashes, cfg.insets)
        smears.add_transitions(template, src, (width, height), fps, len(band), cfg.grid, cfg.smears)
    mono.add_grey(template, src, (width, height), fps, fx)  # on the final clips
    expand_presets(template)  # presets → tracks (ADR 0003)
    apply_reference_layout(src, template)
    validate_project(template)
    return template


def describe_slots(src: Path, template: dict[str, Any], cfg: AnalyzerConfig, out: Path) -> None:
    """Slot signatures with SigLIP 2 (signatures.py); embeddings go to `out`/embeddings.npz."""
    began = time.monotonic()
    embedder = signatures.Siglip(signatures.model_dir(cfg.models))
    vectors = signatures.describe(src, template, cfg.signatures, cfg.mood, embedder)
    validate_project(template)
    signatures.save_npz(out / "embeddings.npz", vectors)
    print(f"signatures: {len(vectors)} embeddings in {time.monotonic() - began:.1f} s")


def main() -> None:
    ap = argparse.ArgumentParser(description="Turn a reference Reel into a template JSON.")
    ap.add_argument("--reel", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=REPO / "build/analyze")
    ap.add_argument("--id", default="analyzed", help="template id")
    args = ap.parse_args()
    cfg = AnalyzerConfig.load()
    with reference_for_analysis(args.reel, cfg.ingest["max_drift_frames"]) as reference:
        template = analyze(reference, args.id, cfg)
        titles = florence_text.add_to_template(reference, template, cfg)
        args.out.mkdir(parents=True, exist_ok=True)
        cutouts.add_cutouts(reference, template, args.out, titles, cfg.models)
        expand_presets(template)
        validate_project(template)
        describe_slots(reference, template, cfg, args.out)
    target = args.out / "template.json"
    target.write_text(json.dumps(template, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    clips = sum(1 for la in template["layers"] if la["type"] == "video_region")
    texts = sum(1 for la in template["layers"] if la["type"] == "text")
    beats = len(template["music"]["beatsMs"])
    print(f"template: written ({clips} clips, {texts} text layers, {beats} beats)")


if __name__ == "__main__":
    main()
