"""Assemble the measured pieces into a template JSON (pure; no ffmpeg here)."""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

from copycut_schema.presets import expand_presets

from .cuts import Pop
from .layout import Band, band_keyframes
from .transitions import Soft, warm_flash_end

SIDE_TOLERANCE_PX = 2  # a band edge this close to the footage box is "fully open"
SHORT_SIDE = 1080  # delivery size of the canvas short side (CLAUDE.md §6); ratio is the reference's


@dataclass(frozen=True, slots=True)
class Measured:
    """Everything the analyzer measured about one Reel."""

    width: int
    height: int
    fps: int
    frames: int
    band: list[Band | None]  # cleaned band per frame
    episodes: list[tuple[int, int]]
    cuts: list[int]
    pops: list[Pop]  # already snapped to region boundaries
    change: list[float]  # share of the band that changed, per frame
    colour: list[tuple[int, int, int]]  # mean Y, U, V of the footage box, per frame
    texts: list[dict[str, Any]]  # ready text layers
    bpm: float | None
    beats_ms: list[int]
    soft: dict[int, Soft]  # boundary frame (cut or pop) → measured soft transition


def canvas_size(width: int, height: int) -> dict[str, int]:
    """The reference's own aspect ratio at delivery size: short side 1080, even sides."""
    short = min(width, height)
    w, h = (2 * round(SHORT_SIDE * width / short / 2), 2 * round(SHORT_SIDE * height / short / 2))
    return {"width": w, "height": h}


def ms(frame: int, fps: int) -> int:
    """Frame → ms, round half up (same rule as the renderer and exporter)."""
    return (2 * frame * 1000 + fps) // (2 * fps)


def footage_box(band: list[Band | None]) -> Band:
    """Largest vertical extent the band ever reaches: where footage is laid out."""
    present = [b for b in band if b is not None]
    if not present:
        raise ValueError("no footage band found: this Reel is outside the supported family")
    return min(b[0] for b in present), max(b[1] for b in present)


def colour_mood(luma: float, u: float, v: float, cfg: dict[str, Any]) -> str:
    """`colorMood` of an average colour: mean Y and U, V centred on 0 (8-bit scale)."""
    saturation = (u * u + v * v) ** 0.5
    if luma <= cfg["dark_luma"]:
        return "dark"
    if v - u >= cfg["warm_cool_split"]:
        return "warm"
    if u - v >= cfg["warm_cool_split"]:
        return "cool"
    if luma >= cfg["bright_luma"]:
        return "bright"
    if saturation >= cfg["saturated_saturation"]:
        return "saturated"
    if saturation <= cfg["muted_saturation"]:
        return "muted"
    return "neutral"


def mood_and_motion(m: Measured, start: int, end: int, cfg: dict[str, Any]) -> dict[str, Any]:
    """Colour mood and camera motion of frames [start, end), from averages only."""
    frames = range(start, min(end, len(m.colour)))
    n = max(1, len(frames))
    luma = sum(m.colour[f][0] for f in frames) / n
    u = sum(m.colour[f][1] for f in frames) / n - 128
    v = sum(m.colour[f][2] for f in frames) / n - 128
    mood = colour_mood(luma, u, v, cfg)
    inner = [m.change[f] for f in range(start + 1, min(end, len(m.change)))]
    moving = (sum(inner) / len(inner)) if inner else 0.0
    if moving <= cfg["still_motion"]:
        motion = {"type": "static", "speed": "slow"}
    else:
        speed = "slow" if moving <= 3 * cfg["still_motion"] else "medium"
        motion = {"type": "handheld", "speed": speed}  # direction is not measured
    return {"colorMood": mood, "motion": motion}


def _rect(m: Measured, x0: int, x1: int, top: int, bottom: int) -> dict[str, float]:
    return {
        "x": round(x0 / m.width, 4),
        "y": round(top / m.height, 4),
        "w": round((x1 - x0) / m.width, 4),
        "h": round(max(1, bottom - top) / m.height, 4),
    }


def _covers(a: Pop, b: Pop) -> bool:
    """`a` covers at least 90% of `b`'s columns."""
    return min(a.x1, b.x1) - max(a.x0, b.x0) >= 0.9 * (b.x1 - b.x0)


def _spans(m: Measured) -> list[tuple[int, int, int, int, int]]:
    """(start, end, x0, x1, zIndex) for every footage layer, in timeline order."""
    out: list[tuple[int, int, int, int, int]] = []
    for ep_start, ep_end in m.episodes:
        marks = [ep_start, *[c for c in m.cuts if ep_start < c < ep_end], ep_end]
        for start, end in itertools.pairwise(marks):
            pops = sorted((p for p in m.pops if start < p.frame < end), key=lambda p: p.frame)
            base_end = end
            if pops:
                # the base clip stays until the regions that popped over it cover the full width
                covered: list[tuple[int, int]] = []
                for pop in pops:
                    covered.append((pop.x0, pop.x1))
                    edge = 0
                    for x0, x1 in sorted(covered):
                        if x0 > edge + SIDE_TOLERANCE_PX:
                            break
                        edge = max(edge, x1)
                    if edge >= m.width - SIDE_TOLERANCE_PX:
                        base_end = pop.frame
                        break
            out.append((start, base_end, 0, m.width, 0))
            for n, p in enumerate(pops):
                # a region lasts until a later pop covers it (a split screen replaces panels)
                later = (q.frame for q in pops[n + 1 :] if _covers(q, p))
                out.append((p.frame, next(later, end), p.x0, p.x1, 1))
    return sorted(out)


def _apply_soft(
    m: Measured, spans: list[tuple[int, int, int, int, int]], layers: list[dict[str, Any]]
) -> None:
    """Turn measured soft transitions into layer timing (in place).

    Fade: the incoming clip starts at the first in-between frame and ramps in over the outgoing
    one, which stays until the fade ends. Dip: the outgoing clip ramps out to black up to the
    detected cut, the incoming one ramps in from black after it.
    """
    for i, (start, _, x0, x1, z) in enumerate(spans):
        soft = m.soft.get(start)
        before = next(
            (j for j, sp in enumerate(spans) if sp[1] == start and sp[2:] == (x0, x1, z)), None
        )
        if soft is None or before is None:
            continue
        incoming, outgoing = layers[i], layers[before]
        if soft.kind == "fade":
            moved = ms(start, m.fps) - ms(soft.start, m.fps)
            incoming["startMs"] = ms(soft.start, m.fps)
            incoming["slot"]["signature"]["minContinuousMs"] += moved
            if "mask" in incoming:
                for key in incoming["mask"]["keyframes"]:
                    key["tMs"] += moved
            fade_end = ms(min(soft.end, m.frames), m.fps)
            outgoing["endMs"] = fade_end
            outgoing["slot"]["signature"]["minContinuousMs"] += fade_end - ms(start, m.fps)
            duration = fade_end - ms(soft.start, m.fps)
            add_preset(incoming, "fade_in", 0, duration)
        else:  # a dip: out to black up to the cut, in from black after it
            out_len = outgoing["endMs"] - outgoing["startMs"]
            add_preset(
                outgoing, "fade_out", out_len - (ms(start, m.fps) - ms(soft.start, m.fps)), out_len
            )
            add_preset(incoming, "fade_in", 0, ms(soft.end, m.fps) - ms(start, m.fps))


def add_preset(layer: dict[str, Any], name: str, frm: int, to: int) -> None:
    """Keep a measured opacity transition inside the shot and after its preceding fade."""
    previous = layer.get("presets", [])
    start = max(frm, previous[-1]["toMs"] if previous else 0)
    end = min(to, layer["endMs"] - layer["startMs"])
    if start < end:
        layer.setdefault("presets", []).append({"name": name, "fromMs": start, "toMs": end})


def is_preview_watermark(layer: dict[str, Any]) -> bool:
    """Recognize the explicit CapCut mark in the preview's two branding corners."""
    x, y = layer["position"]["x"], layer["position"]["y"]
    branding_corner = (x >= 0.75 and y <= 0.08) or (x <= 0.25 and y >= 0.9)
    words = layer["text"].casefold().split()
    return branding_corner and any(word.strip(".,:;") == "capcut" for word in words)


def start_beats(
    starts: list[int], bounds: list[int], beats: list[int], bpm: float | None, fps: int,
    cfg: dict[str, Any],
) -> list[int | None]:  # fmt: skip
    """Index of the beat each clip start (ms) lands on, or None.

    A start lands on a beat when one falls from `start_beat_lag_frames` before it to
    `start_beat_lead_frames` after it (editors cut slightly ahead of the hit). Cuts closer to
    a neighbouring boundary (`bounds`, ms) than `start_beat_min_gap` beats come faster than
    the beat: they sit on subdivisions, and a beat near one of them is not a choice the edit
    made, so they get no index.
    """
    if bpm is None or not beats:
        return [None] * len(starts)
    period = 60000 / bpm
    frame = 1000 / fps
    out: list[int | None] = []
    for start in starts:
        gaps = [abs(b - start) for b in bounds if b != start]
        if gaps and min(gaps) < cfg["start_beat_min_gap"] * period:
            out.append(None)
            continue
        idx = min(range(len(beats)), key=lambda i: abs(beats[i] - start))
        lead = beats[idx] - start
        fits = (
            -cfg["start_beat_lag_frames"] * frame <= lead <= cfg["start_beat_lead_frames"] * frame
        )
        out.append(idx if fits else None)
    return out


def build_template(
    m: Measured, template_id: str, cfg_layout: dict[str, Any], cfg_mood: dict[str, Any],
    cfg_audio: dict[str, Any],
) -> dict[str, Any]:  # fmt: skip
    top, bottom = footage_box(m.band)
    layers: list[dict[str, Any]] = []
    spans = _spans(m)
    bounds = sorted({ms(f, m.fps) for sp in spans for f in sp[:2]})
    beat_of = start_beats(
        [ms(sp[0], m.fps) for sp in spans], bounds, m.beats_ms, m.bpm, m.fps, cfg_audio
    )
    for number, (start, end, x0, x1, z) in enumerate(spans, start=1):
        slot_id = f"shot_{number:03d}"
        layer: dict[str, Any] = {
            "id": f"clip_{number:03d}",
            "type": "video_region",
            "startMs": ms(start, m.fps),
            "endMs": ms(end, m.fps),
            "zIndex": z,
            "geometry": {
                "keyframes": [{"tMs": 0, **_rect(m, x0, x1, top, bottom), "ease": "hold"}],
                "fit": "cover",
            },
            "slot": {
                "slotId": slot_id,
                "signature": {
                    "refFrames": [f"emb:ref/{slot_id}_{p}" for p in ("start", "mid", "end")],
                    **mood_and_motion(m, start, end, cfg_mood),
                    "minContinuousMs": ms(end, m.fps) - ms(start, m.fps),
                    "pose": None,
                },
                "source": None,
            },
            "effects": [],
        }
        if beat_of[number - 1] is not None:
            layer["startBeat"] = beat_of[number - 1]
        keys = band_keyframes(m.band, start, end, cfg_layout["keyframe_tolerance_px"])
        open_all_along = all(
            abs(t - top) <= SIDE_TOLERANCE_PX and abs(b - bottom) <= SIDE_TOLERANCE_PX
            for _, t, b in keys
        )
        if keys and not open_all_along:
            # the band opens or closes over footage that does not move: a clip window (mask)
            layer["mask"] = {
                "keyframes": [
                    {
                        "tMs": ms(f, m.fps) - ms(start, m.fps),
                        **_rect(m, x0, x1, t, b),
                        "ease": "linear",
                    }
                    for f, t, b in keys
                ]
            }
        layers.append(layer)
    _apply_soft(m, spans, layers)
    duration_ms = ms(m.frames, m.fps)
    editorial_text = [layer for layer in m.texts if not is_preview_watermark(layer)]
    layers.extend(
        {**layer, "endMs": min(layer["endMs"], duration_ms)}
        for layer in editorial_text
        if layer["startMs"] < duration_ms
    )

    sections = [{"name": "section_1", "startMs": 0}]
    marks = sorted({f for ep in m.episodes for f in ep if 0 < f < m.frames})
    for mark in marks:
        sections.append({"name": f"section_{len(sections) + 1}", "startMs": ms(mark, m.fps)})

    warnings = [
        {
            "code": "LOW_CONFIDENCE",
            "message": "Produced automatically. Shot type and subject are zero-shot model labels "
            "(weak ones are flagged per layer). Cut-outs are found only as a subject held over "
            "a cut/pop or arriving before its own cut, inside the band. Fades and dips to black "
            "are fitted at every boundary; other soft "
            "transitions (wipes, zooms) are reported as cuts. Review before publishing.",
        }
    ]
    for layer in editorial_text:
        if layer["startMs"] >= duration_ms:
            continue
        warnings.append(
            {
                "code": "FONT_APPROXIMATED",
                "layerId": layer["id"],
                "message": "The font is the nearest of the candidate fonts installed where the "
                "analyzer ran (or a default family when none fits), not an identification of the "
                "exact font. Size, position, colour and letter spacing are measured from pixels.",
            }
        )
    music: dict[str, Any] = {"assetId": None, "beatsMs": m.beats_ms, "sections": sections}
    if m.bpm is not None:
        music["bpm"] = m.bpm
    template = {
        "schemaVersion": "1.1",
        "id": template_id,
        "kind": "template",
        "meta": {
            "durationMs": duration_ms,
            "fps": m.fps,
            **canvas_size(m.width, m.height),
            "styleFamily": "black-bg-strips",
        },
        "assets": [],
        "music": music,
        "background": {"type": "solid", "color": "#000000"},
        "layers": layers,
        "provenance": {"createdBy": "analyzer"},
        "warnings": warnings,
    }
    expand_presets(template)  # presets → tracks (ADR 0003)
    return template


def add_warm_flashes(
    template: dict[str, Any],
    episodes: list[tuple[int, int]],
    colour: list[tuple[int, int, int]],
    fps: int,
    settings: dict[str, Any],
) -> None:
    """Draw measured warm flashes that bridge gaps between footage episodes."""
    for (_, start), (resume, _) in pairwise(episodes):
        flash_end = warm_flash_end(colour, start, resume, fps, settings)
        if flash_end is None:
            continue
        start_ms, resume_ms, end_ms = (ms(frame, fps) for frame in (start, resume, flash_end))
        layer_id = f"warm_flash_{start}"
        template["layers"].append({
            "id": layer_id, "type": "shape", "zIndex": 5, "startMs": start_ms, "endMs": end_ms,
            "fill": {"kind": "gradient", "colors": ["#401519", "#F66B25", "#FFF1B0"], "angle": 25},
            "tracks": {"opacity": [
                {"tMs": 0, "v": 1, "ease": "hold"},
                {"tMs": resume_ms - start_ms, "v": 1, "ease": "linear"},
                {"tMs": end_ms - start_ms, "v": 0, "ease": "linear"},
            ]},
        })  # fmt: skip
        template["warnings"].append(
            {
                "code": "UNSUPPORTED_EFFECT",
                "layerId": layer_id,
                "message": "A warm flash was approximated with a gradient and an opacity fade.",
            }
        )
