"""Reference Reel → template JSON.

    python -m aurashot_analyzer.run --reel FILE [--out DIR] [--id NAME]

Supported family today: footage in a band on a plain dark background, hard cuts, regions that
pop in side by side, text shown at least once on the bare background. Anything else is either
reported in the template's warnings or not detected (see services/analyzer/CLAUDE.md).

Messages carry counts only, never file names or text content.
"""

from __future__ import annotations

import argparse
import itertools
import json
import tempfile
from pathlib import Path
from typing import Any

from aurashot_media import MediaLimits
from aurashot_schema import validate_project

from . import audio, cuts, layout, profiles, text
from .build import Measured, build_template, footage_box, ms
from .config import AnalyzerConfig
from .ingest import ingest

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


def measure_text(
    src: Path, m_band: list[layout.Band | None], width: int, height: int, fps: int,
    occupancy: list[bytes], cfg: dict[str, Any],
) -> list[dict[str, Any]]:  # fmt: skip
    """Text layers: found on a text-only frame, timed by following their glyphs over footage."""
    alone = [m_band[i] is None and any(occupancy[i]) for i in range(len(occupancy))]
    if not any(alone):
        return []
    start = alone.index(True)
    last_alone = start
    while last_alone + 1 < len(alone) and alone[last_alone + 1]:
        last_alone += 1
    rgb = profiles.frame_rgb(src, last_alone, width, height)
    groups = text.find_groups(rgb, width, height, cfg)
    if not groups:
        return []

    # Follow the glyphs after footage appears behind them: bright under the glyph mask and
    # clearly brighter than the ring around it means the text is still on screen.
    x0 = max(0, min(g.x0 for g in groups) - MASK_PAD)
    y0 = max(0, min(g.y0 for g in groups) - MASK_PAD)
    x1 = min(width, max(g.x1 for g in groups) + MASK_PAD)
    y1 = min(height, max(g.y1 for g in groups) + MASK_PAD)
    box = profiles.Box(x0, y0, x1 - x0, y1 - y0)
    ink = [
        (299 * rgb[i] + 587 * rgb[i + 1] + 114 * rgb[i + 2]) // 1000 > cfg["ink_luma"]
        for y in range(y0, y1)
        for i in range((y * width + x0) * 3, (y * width + x1) * 3, 3)
    ]
    near = _dilate(ink, box.w, box.h, 1)
    far = _dilate(ink, box.w, box.h, 5)
    ring = [f and not n for f, n in zip(far, near, strict=True)]
    end = last_alone + 1
    with tempfile.TemporaryDirectory() as tmp:
        inside_pgm, ring_pgm = Path(tmp) / "inside.pgm", Path(tmp) / "ring.pgm"
        profiles.write_pgm(inside_pgm, box.w, box.h, bytes(255 if v else 0 for v in ink))
        profiles.write_pgm(ring_pgm, box.w, box.h, bytes(255 if v else 0 for v in ring))
        area = box.w * box.h
        inside = [v * area / max(1, sum(ink)) for v in profiles.masked_mean(src, box, inside_pgm)]
        around = [v * area / max(1, sum(ring)) for v in profiles.masked_mean(src, box, ring_pgm)]
    reference = inside[last_alone]
    misses = 0
    for f in range(last_alone + 1, len(inside)):
        present = inside[f] >= 0.8 * reference and inside[f] - around[f] >= cfg["present_contrast"]
        misses = 0 if present else misses + 1
        if present:
            end = f + 1
        elif misses > 2:
            break

    layers: list[dict[str, Any]] = []
    for number, group in enumerate(groups, start=1):
        size_rel, spacing = text.style_of(group, height, cfg)
        # a group whose pixels keep changing before it settles is animating in (scramble)
        gbox = profiles.Box(group.x0, group.y0, group.x1 - group.x0, group.y1 - group.y0)
        changed = [
            sum(c) / 255 / len(c) for c in profiles.change_columns(src, gbox, 60, len(occupancy))
        ]
        active = [
            f for f in range(start + 1, last_alone + 1) if changed[f] > cfg["scramble_change"]
        ]
        animation = {"in": "none", "out": "none", "durationMs": 0}
        if len(active) >= 3:
            animation = {
                "in": "scramble",
                "out": "none",
                "durationMs": ms(active[-1], fps) - ms(start, fps),
            }
        layers.append(
            {
                "id": f"text_{number}",
                "type": "text",
                "startMs": ms(start, fps),
                "endMs": ms(end, fps),
                "zIndex": 10,
                "text": text.read_text(src, last_alone, group) or "TEXT",
                "editable": True,
                "position": {
                    "x": round((group.x0 + group.x1) / 2 / width, 4),
                    "y": round((group.y0 + group.y1) / 2 / height, 4),
                },
                "style": {
                    "fontFamily": cfg["default_font"],
                    "weight": 400,
                    "sizeRel": size_rel,
                    "color": group.colour,
                    "letterSpacing": spacing,
                    "align": "center",
                },
                "animation": animation,
            }
        )
    return layers


def analyze(src: Path, template_id: str, cfg: AnalyzerConfig) -> dict[str, Any]:
    info = ingest(src, MediaLimits.load())
    if not info.width or not info.height or not info.fps:
        raise SystemExit("reference has no usable video stream")
    width, height, fps = info.width, info.height, round(info.fps)

    occupancy = profiles.occupancy_rows(src, height, cfg.layout["background_luma"])
    raw_band = layout.bands(occupancy, cfg.layout["row_fill"])
    episodes = layout.episodes(raw_band, cfg.layout["min_episode_frames"])
    in_episode = [any(s <= f < e for s, e in episodes) for f in range(len(raw_band))]
    raw_band = [b if keep else None for b, keep in zip(raw_band, in_episode, strict=True)]

    changed_rows = profiles.change_rows(src, height, cfg.cuts["pixel_change"], len(raw_band))
    change = cuts.change_fraction(changed_rows, raw_band)
    cut_frames = cuts.full_cuts(change, raw_band, cfg.cuts)
    band = layout.fix_dark_footage(
        raw_band, _clip_segments(episodes, cut_frames), cfg.layout["dark_fix_tolerance_px"]
    )

    top, bottom = footage_box(band)
    box = profiles.Box(0, top, width, bottom - top)
    changed_cols = profiles.change_columns(src, box, cfg.cuts["pixel_change"], len(band))
    pops = cuts.region_pops(changed_cols, band, box.h, set(cut_frames), cfg.regions)
    if pops:
        edges = profiles.edge_columns(src, box, cfg.regions["edge_gradient"])
        snapped = []
        for pop in pops:
            # look for boundaries once the regions have settled, before the next cut
            later = [c for c in cut_frames if c > pops[-1].frame]
            episode_end = next(e for s, e in episodes if s <= pop.frame < e)
            until = min([*later, episode_end])
            window = range(min(pops[-1].frame + 8, until - 1), until)
            lines = cuts.boundaries(edges, window, cfg.regions["edge_rows"])
            snapped.append(cuts.snap(pop, lines, width, cfg.regions["snap_width"]))
        pops = snapped

    pcm = profiles.decode_audio(src, cfg.audio["sample_rate"])
    bpm, beats = audio.analyze_audio(
        pcm, cfg.audio["sample_rate"], cfg.audio["min_bpm"], cfg.audio["max_bpm"]
    )
    measured = Measured(
        width=width, height=height, fps=fps, frames=len(band), band=band, episodes=episodes,
        cuts=cut_frames, pops=pops, change=change, colour=profiles.mean_colour(src, box),
        texts=measure_text(src, band, width, height, fps, occupancy, cfg.text),
        bpm=bpm, beats_ms=beats,
    )  # fmt: skip
    template = build_template(measured, template_id, cfg.layout, cfg.mood)
    validate_project(template)
    return template


def main() -> None:
    ap = argparse.ArgumentParser(description="Turn a reference Reel into a template JSON.")
    ap.add_argument("--reel", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=REPO / "build/analyze")
    ap.add_argument("--id", default="analyzed", help="template id")
    args = ap.parse_args()
    template = analyze(args.reel, args.id, AnalyzerConfig.load())
    args.out.mkdir(parents=True, exist_ok=True)
    target = args.out / "template.json"
    target.write_text(json.dumps(template, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    clips = sum(1 for la in template["layers"] if la["type"] == "video_region")
    texts = len(template["layers"]) - clips
    beats = len(template["music"]["beatsMs"])
    print(f"template: {target}  ({clips} clips, {texts} text layers, {beats} beats)")


if __name__ == "__main__":
    main()
