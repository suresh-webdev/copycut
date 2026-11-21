"""Grading step 1: measure each selected interval and correct it to a neutral, consistent start.

    python -m copycut_footage.grade --project build/match/project.json --media build/match/public

Colourists correct before they grade: the creative look (hero clip, look family, matching every
clip to the hero) only works on footage that already agrees on exposure, contrast and white
balance. Golden hour, blue hour and night keep their warm or cool light, because that light is
the mood, not a camera error; only the green/magenta tint is corrected there. Every move goes
part of the way to its target and is capped, so nothing clips and noise is not dragged up.

Colour statistics only, no model. Writes to `--out`: `project.json` (the project with each
slot's correction as a `color_correct` effect, rendered by `make render-project`), `grade.json`
(light class, stats, correction per slot) and before|after stills. Prints ids and counts only.
"""

from __future__ import annotations

import argparse
import colorsys
import json
import math
import subprocess
import tomllib
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from importlib import resources
from pathlib import Path
from statistics import median
from typing import Any, Literal

from copycut_schema import validate_project

from .colour import RGB, ClipStats, stats_from_sums
from .look import (
    LookConfig,
    apply_look,
    choose_look,
    look_effect,
    look_for,
    match_to_hero,
    pick_hero,
)
from .profile import Profile, digest, load

REPO = Path(__file__).resolve().parents[4]
FFMPEG_TIMEOUT_S = 120
Light = Literal["night", "golden", "blue_hour", "flat", "day"]
KEEPS_LIGHT: frozenset[Light] = frozenset({"night", "golden", "blue_hour"})


@dataclass(frozen=True, slots=True)
class GradeConfig:
    sample_fps: float
    sample_width: int
    night_mid: float
    golden_warmth: float
    blue_hour_mid: float
    blue_hour_warmth: float
    flat_span: float
    target_black: float
    target_white: float
    levels_strength: float
    night_levels_strength: float
    max_gain: float
    min_gain: float
    max_offset: float
    min_span: float
    exposure_strength: float
    min_mid: float
    max_mid: float
    max_gamma_shift: float
    wb_strength: float
    wb_max_change: float
    neutral_max_sat: float
    neutral_min_luma: float
    neutral_max_luma: float
    min_neutral_share: float
    hue_min_sat: float
    green_hue: tuple[float, float]
    blue_hue: tuple[float, float]

    @classmethod
    def load(cls, path: Path | None = None) -> GradeConfig:
        if path is None:
            text = resources.files("copycut_footage").joinpath("grade_config.toml").read_text()
        else:
            text = path.read_text("utf-8")
        c = tomllib.loads(text)
        s, li, lv, ex, wb = (
            c["sampling"],
            c["light"],
            c["levels"],
            c["exposure"],
            c["white_balance"],
        )
        return cls(
            sample_fps=float(s["fps"]),
            sample_width=int(s["width"]),
            night_mid=float(li["night_mid"]),
            golden_warmth=float(li["golden_warmth"]),
            blue_hour_mid=float(li["blue_hour_mid"]),
            blue_hour_warmth=float(li["blue_hour_warmth"]),
            flat_span=float(li["flat_span"]),
            target_black=float(lv["target_black"]),
            target_white=float(lv["target_white"]),
            levels_strength=float(lv["strength"]),
            night_levels_strength=float(lv["night_strength"]),
            max_gain=float(lv["max_gain"]),
            min_gain=float(lv["min_gain"]),
            max_offset=float(lv["max_offset"]),
            min_span=float(lv["min_span"]),
            exposure_strength=float(ex["strength"]),
            min_mid=float(ex["min_mid"]),
            max_mid=float(ex["max_mid"]),
            max_gamma_shift=float(ex["max_gamma_shift"]),
            wb_strength=float(wb["strength"]),
            wb_max_change=float(wb["max_gain_change"]),
            neutral_max_sat=float(wb["neutral_max_sat"]),
            neutral_min_luma=float(wb["neutral_min_luma"]),
            neutral_max_luma=float(wb["neutral_max_luma"]),
            min_neutral_share=float(wb["min_neutral_share"]),
            hue_min_sat=float(c["content"]["min_sat"]),
            green_hue=(float(c["content"]["green_hue"][0]), float(c["content"]["green_hue"][1])),
            blue_hue=(float(c["content"]["blue_hue"][0]), float(c["content"]["blue_hue"][1])),
        )


@dataclass(frozen=True, slots=True)
class Correction:
    gains: RGB  # white balance, per channel
    scale: float  # levels: out = in * scale + offset
    offset: float
    gamma: float  # midtones: out ** gamma (below 1 brightens)


def _luma(r: float, g: float, b: float) -> float:
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _pct(sorted_values: Sequence[float], q: float) -> float:
    return sorted_values[min(len(sorted_values) - 1, int(q * len(sorted_values)))]


def measure(pixels: Sequence[RGB], cfg: GradeConfig) -> ClipStats:
    """Pure: RGB pixels (0-1) of one interval's sampled frames → its colour statistics."""
    if not pixels:
        raise ValueError("no pixels to measure")
    lumas = [_luma(*p) for p in pixels]
    order = sorted(range(len(pixels)), key=lumas.__getitem__)
    ys = [lumas[i] for i in order]
    top = [pixels[i] for i in order[int(0.9 * len(order)) :]]
    sats = [(max(p) - min(p)) / max(p) if max(p) > 0 else 0.0 for p in pixels]
    neutral = [
        p
        for p, y, s in zip(pixels, lumas, sats, strict=True)
        if s <= cfg.neutral_max_sat and cfg.neutral_min_luma <= y <= cfg.neutral_max_luma
    ]
    mean_neutral: RGB | None = None
    if neutral and len(neutral) >= cfg.min_neutral_share * len(pixels):
        n = len(neutral)
        mean_neutral = (
            sum(p[0] for p in neutral) / n,
            sum(p[1] for p in neutral) / n,
            sum(p[2] for p in neutral) / n,
        )
    hues = [
        colorsys.rgb_to_hsv(*p)[0] * 360 for p, s in zip(pixels, sats, strict=True)
        if s >= cfg.hue_min_sat
    ]  # fmt: skip
    return ClipStats(
        black=_pct(ys, 0.02),
        mid=_pct(ys, 0.5),
        white=_pct(ys, 0.98),
        sat=sum(sats) / len(sats),
        warmth=sum(p[0] - p[2] for p in top) / len(top),
        neutral=mean_neutral,
        green=sum(cfg.green_hue[0] <= h <= cfg.green_hue[1] for h in hues) / len(pixels),
        blue=sum(cfg.blue_hue[0] <= h <= cfg.blue_hue[1] for h in hues) / len(pixels),
    )


def classify(s: ClipStats, cfg: GradeConfig) -> Light:
    if s.mid < cfg.night_mid:
        return "night"
    if s.warmth >= cfg.golden_warmth:
        return "golden"
    if s.mid < cfg.blue_hour_mid and s.warmth <= cfg.blue_hour_warmth:
        return "blue_hour"
    if s.white - s.black < cfg.flat_span:
        return "flat"
    return "day"


def reel_mid(stats: Sequence[tuple[ClipStats, Light]], cfg: GradeConfig) -> float:
    """Exposure target shared by the whole Reel: the clips' typical mid, inside a safe range.

    Night clips are left out so they don't pull the day clips darker.
    """
    mids = [s.mid for s, light in stats if light != "night"]
    target = median(mids) if mids else (cfg.min_mid + cfg.max_mid) / 2
    return min(cfg.max_mid, max(cfg.min_mid, target))


def _clamp(x: float, lo: float, hi: float) -> float:
    return min(hi, max(lo, x))


def white_balance(s: ClipStats, light: Light, cfg: GradeConfig) -> RGB:
    if s.neutral is None or min(s.neutral) < 1e-3:
        return (1.0, 1.0, 1.0)
    y = _luma(*s.neutral)
    r, g, b = (y / c for c in s.neutral)
    if light in KEEPS_LIGHT:
        # keep the warm/cool balance (R vs B), fix only the green/magenta tint
        r = b = math.sqrt(r * b)
    lo, hi = 1 - cfg.wb_max_change, 1 + cfg.wb_max_change
    r, g, b = (_clamp(1 + cfg.wb_strength * (k - 1), lo, hi) for k in (r, g, b))
    return (r, g, b)


def correct(s: ClipStats, light: Light, target_mid: float, cfg: GradeConfig) -> Correction:
    """Pure: one interval's stats → white balance, levels and midtone correction."""
    night = light == "night"
    k = cfg.night_levels_strength if night else cfg.levels_strength
    new_black = s.black + k * (cfg.target_black - s.black)
    new_white = s.white + k * (cfg.target_white - s.white)
    if night:
        new_white = min(new_white, s.white)  # night is never brightened at the top
    span = s.white - s.black
    if span < cfg.min_span:  # stretching one uniform surface would invent contrast
        scale, offset = 1.0, 0.0
    else:
        scale = _clamp((new_white - new_black) / span, cfg.min_gain, cfg.max_gain)
        # a capped stretch can't reach the target black; keep it lighter rather than overshoot
        offset = _clamp(new_black - scale * s.black, -cfg.max_offset, cfg.max_offset)

    mid = _clamp(s.mid * scale + offset, 1e-3, 1 - 1e-3)
    goal = mid + cfg.exposure_strength * (target_mid - mid)
    if night:
        goal = min(goal, mid)
    gamma = math.log(goal) / math.log(mid) if goal > 0 else 1.0
    gamma = _clamp(gamma, 1 - cfg.max_gamma_shift, 1 + cfg.max_gamma_shift)
    return Correction(white_balance(s, light, cfg), scale, offset, gamma)


def apply(value: float, channel: int, c: Correction) -> float:
    """Pure: one channel value (0-1) through the correction; the renderer's SVG does the same."""
    return float(_clamp(value * c.gains[channel] * c.scale + c.offset, 0.0, 1.0) ** c.gamma)


def read_pixels(src: Path, in_ms: int, out_ms: int, cfg: GradeConfig) -> list[RGB]:
    """Small RGB frames of one interval, sampled evenly (at least one frame)."""
    dur_s = max((out_ms - in_ms) / 1000, 0.04)
    fps = max(cfg.sample_fps, 1.5 / dur_s)
    chain = f"fps={fps:.4f},scale={cfg.sample_width}:-2:flags=area,format=rgb24"
    cmd = [
        "ffmpeg", "-nostdin", "-v", "error", "-ss", f"{in_ms / 1000:.3f}", "-i", str(src),
        "-t", f"{dur_s:.3f}", "-map", "0:v:0", "-an", "-vf", chain, "-f", "rawvideo", "-",
    ]  # fmt: skip
    raw = subprocess.run(cmd, capture_output=True, check=True, timeout=FFMPEG_TIMEOUT_S).stdout
    return [(raw[i] / 255, raw[i + 1] / 255, raw[i + 2] / 255) for i in range(0, len(raw) - 2, 3)]


def write_still(
    src: Path, t_ms: int, c: Correction, look: dict[str, Any] | None, out: Path
) -> None:
    """Before (left) | after (right) at one moment: correction, then the look exactly as the
    renderer computes it (`apply` + `apply_look`), so the still is a faithful preview."""
    width = 360
    cmd = [
        "ffmpeg", "-nostdin", "-v", "error", "-ss", f"{t_ms / 1000:.3f}", "-i", str(src),
        "-frames:v", "1", "-vf", f"scale={width}:-2,format=rgb24", "-f", "rawvideo", "-",
    ]  # fmt: skip
    raw = subprocess.run(cmd, capture_output=True, check=True, timeout=FFMPEG_TIMEOUT_S).stdout
    height = len(raw) // (3 * width)
    if height == 0:
        return  # moment past the end of the file: nothing to show
    after = bytearray(len(raw))
    for i in range(0, width * height * 3, 3):
        px = (
            apply(raw[i] / 255, 0, c),
            apply(raw[i + 1] / 255, 1, c),
            apply(raw[i + 2] / 255, 2, c),
        )
        if look is not None:
            px = apply_look(px, look)
        after[i : i + 3] = bytes(round(v * 255) for v in px)
    rows = b"".join(
        raw[y * width * 3 : (y + 1) * width * 3] + after[y * width * 3 : (y + 1) * width * 3]
        for y in range(height)
    )
    enc = [
        "ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{2 * width}x{height}", "-i", "-", "-frames:v", "1", "-pix_fmt", "yuvj420p",
        str(out),
    ]  # fmt: skip
    subprocess.run(enc, input=rows, check=True, timeout=FFMPEG_TIMEOUT_S)


def _round(obj: Any) -> Any:
    if isinstance(obj, float):
        return round(obj, 4)
    if isinstance(obj, (list, tuple)):
        return [_round(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _round(v) for k, v in obj.items()}
    return obj


def apply_grade(
    project: dict[str, Any],
    rows: list[dict[str, Any]],
    looks: dict[str, dict[str, Any]],
    *,
    preserve_look: bool = False,
) -> dict[str, Any]:
    """Pure: a copy of `project` where each graded slot starts with its `color_correct`, then
    its look (`looks[look name]`, a `color_grade`), before any other effect.

    A slot's linked cut-outs (`cutout.continues`) get the same correction and look, so the
    matted subject never looks different from the footage it was cut from. Older corrections
    and looks are replaced.
    """
    measured_slots = {row["slotId"] for row in rows}
    by_slot = {r["slotId"]: r["correction"] for r in rows if "correction" in r}
    by_look = {r["slotId"]: r["look"] for r in rows if "look" in r}
    doc: dict[str, Any] = json.loads(json.dumps(project))
    authored = {
        layer["slot"]["slotId"]: [e for e in layer.get("effects", []) if e["type"] == "color_grade"]
        for layer in doc["layers"]
        if preserve_look and layer["type"] == "video_region" and not layer.get("cutout")
    }
    for layer in doc["layers"]:
        if layer["type"] != "video_region":
            continue
        slot_id = layer.get("cutout", {}).get("continues") or layer["slot"]["slotId"]
        if slot_id not in measured_slots:
            layer.setdefault("effects", [])
            continue
        drop = ("color_correct", "color_grade")
        effects = [e for e in layer.get("effects", []) if e["type"] not in drop]
        if slot_id in by_slot and layer["slot"].get("source") is not None:
            first = [{"type": "color_correct", "params": by_slot[slot_id]}]
            name = by_look.get(slot_id)
            look = [json.loads(json.dumps(looks[name]))] if name in looks else []
            effects = first + (authored.get(slot_id) or look) + effects
        elif authored.get(slot_id):
            effects = authored[slot_id] + effects
        layer["effects"] = effects
    return doc


def _profile_stats(
    colour: list[tuple[int, list[float]]], in_ms: int, out_ms: int, cfg: GradeConfig
) -> ClipStats:
    """The interval's stats from its clip's stored colour sums (ADR 0004: measured once at
    import): frames inside the interval, else the one nearest its middle."""
    rows = [sums for t, sums in colour if in_ms <= t < out_ms]
    if not rows:
        mid = (in_ms + out_ms) // 2
        rows = [min(colour, key=lambda ts: abs(ts[0] - mid))[1]]
    return stats_from_sums(rows, cfg)


def _grade_rows(
    measured: Sequence[tuple[str, dict[str, Any], ClipStats | None, Light | None]], cfg: GradeConfig
) -> tuple[float, list[dict[str, Any]], dict[str, dict[str, Any]]]:
    target = reel_mid([(s, li) for _, _, s, li in measured if s and li], cfg)
    graded = [(s, li) for _, _, s, li in measured if s is not None and li is not None]
    look_cfg = LookConfig.load()
    hero_i = pick_hero(graded, look_cfg)
    hero = graded[hero_i][0] if hero_i is not None else None
    day_look = choose_look(graded, look_cfg)
    looks = {
        name: _round(look_effect(name, look_cfg.families[name], look_cfg.strength))
        for name in {look_for(li, day_look) for _, li in graded}
    }

    rows: list[dict[str, Any]] = []
    for slot_id, src, s, li in measured:
        row: dict[str, Any] = {"slotId": slot_id, **src}
        if s is None or li is None:
            row["skipped"] = "hdr"
        else:
            c = correct(s, li, target, cfg)
            if hero is not None and s is not hero:
                c = match_to_hero(c, s, li, hero, look_cfg)
            row |= {
                "light": li,
                "hero": s is hero,
                "look": look_for(li, day_look),
                "stats": asdict(s),
                "correction": asdict(c),
            }
        rows.append(_round(row))

    return target, rows, looks


def grade_from_profiles(
    project: dict[str, Any], profiles: dict[str, Profile], *, preserve_look: bool = False
) -> dict[str, Any]:
    """Apply the same grading as the media grader when uploaded SDR profiles contain color."""
    cfg = GradeConfig.load()
    hdr = {asset["id"]: asset.get("hdr", "none") for asset in project["assets"]}
    measured = []
    for layer in project["layers"]:
        if layer["type"] != "video_region" or layer.get("cutout"):
            continue
        src = layer["slot"].get("source")
        if src is None or hdr.get(src["assetId"]) != "none":
            continue
        profile = profiles.get(src["assetId"])
        if profile is None or not profile.colour:
            continue
        stats = _profile_stats(profile.colour, src["inMs"], src["outMs"], cfg)
        measured.append((layer["slot"]["slotId"], src, stats, classify(stats, cfg)))
    if not measured:
        return project
    _, rows, looks = _grade_rows(measured, cfg)
    return apply_grade(project, rows, looks, preserve_look=preserve_look)


def grade_project(
    project: dict[str, Any],
    media: Path,
    out: Path,
    stills: int,
    cfg: GradeConfig,
    profiles: Path | None = None,
) -> list[dict[str, Any]]:
    assets = {a["id"]: a for a in project["assets"]}
    picks: list[tuple[str, dict[str, Any]]] = []
    for layer in project["layers"]:
        source = layer.get("slot", {}).get("source") if layer["type"] == "video_region" else None
        if source is not None:
            picks.append((layer["slot"]["slotId"], source))

    measured: list[tuple[str, dict[str, Any], ClipStats | None, Light | None]] = []
    colour: dict[str, list[tuple[int, list[float]]] | None] = {}
    for slot_id, src in picks:
        asset = assets[src["assetId"]]
        if asset.get("hdr", "none") != "none":
            measured.append((slot_id, src, None, None))  # tone-map to SDR first (renderer)
            continue
        path = media / asset["uri"]
        if profiles is not None and asset["id"] not in colour:
            prof = load(profiles, digest(path), None, allow_previous=True)  # once per clip
            colour[asset["id"]] = prof.colour if prof is not None and prof.colour else None
        stored = colour.get(asset["id"])
        if stored:
            stats = _profile_stats(stored, src["inMs"], src["outMs"], cfg)
        else:  # no stored profile: read the interval itself
            stats = measure(read_pixels(path, src["inMs"], src["outMs"], cfg), cfg)
        measured.append((slot_id, src, stats, classify(stats, cfg)))

    target, rows, looks = _grade_rows(measured, cfg)
    graded_doc = apply_grade(project, rows, looks)
    validate_project(graded_doc)
    out.mkdir(parents=True, exist_ok=True)
    summary = {"reelMid": round(target, 4), "looks": sorted(looks), "slots": rows}
    (out / "grade.json").write_text(json.dumps(summary, indent=1))
    (out / "project.json").write_text(json.dumps(graded_doc, indent=1))
    done = [r for r in rows if "correction" in r]
    step = max(1, len(done) // max(1, stills))
    for r in done[::step][:stills]:
        c = Correction(**{**r["correction"], "gains": tuple(r["correction"]["gains"])})
        uri = assets[r["assetId"]]["uri"]
        mid_ms = (r["inMs"] + r["outMs"]) // 2
        look = looks[r["look"]]["params"]
        write_still(media / uri, mid_ms, c, look, out / f"{r['slotId']}.jpg")
    return rows


def main() -> None:
    ap = argparse.ArgumentParser(description="Per-clip colour correction for a filled project.")
    ap.add_argument("--project", type=Path, default=REPO / "build/match/project.json")
    ap.add_argument("--media", type=Path, default=REPO / "build/match/public")
    ap.add_argument("--out", type=Path, default=REPO / "build/grade")
    ap.add_argument("--stills", type=int, default=8, help="before|after stills to write")
    ap.add_argument(
        "--profiles", type=Path, default=REPO / "build/profiles",
        help="footage profiles from matching: colour measured once, no decode here",
    )  # fmt: skip
    args = ap.parse_args()
    project = json.loads(args.project.read_text("utf-8"))
    rows = grade_project(
        project, args.media, args.out, args.stills, GradeConfig.load(), args.profiles
    )
    lights = Counter(r.get("light", "skipped") for r in rows)
    looks = Counter(r["look"] for r in rows if "look" in r)
    hero = next((r["slotId"] for r in rows if r.get("hero")), None)
    print(f"graded {len(rows)} slots: " + ", ".join(f"{k} {v}" for k, v in sorted(lights.items())))
    print("looks: " + ", ".join(f"{k} {v}" for k, v in sorted(looks.items())) + f"; hero: {hero}")


if __name__ == "__main__":
    main()
