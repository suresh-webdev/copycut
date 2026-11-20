"""Grading step 2: the creative look for the whole Reel, with skin protected.

After every clip is corrected (grade.py), the grader:
1. picks a HERO clip: the brightest well-exposed one (how editors start: set the look on the
   best shot, match the rest to it);
2. pulls each clip's highlight warmth part of the way to the hero's, except golden hour, blue
   hour and night, whose light is the mood;
3. chooses ONE daytime look family for the Reel from what its non-night clips are (golden
   light, lots of greenery, flat/overcast, or clean daylight); night clips get the night look.
   The families share gentle contrast and saturation, so the Reel still reads as one piece;
4. writes the look as explicit numbers (per-channel tone tables + saturation) in a
   `color_grade` effect, so the renderer stays a pure function of the JSON.

Skin protection: the look is blended back toward the corrected picture where a pixel's colour
is in the skin-tone range (R > G > B, not strongly saturated). Colour only, no detection, so
nothing about a person is identified or stored. The same mask runs in the renderer's SVG filter
(`LookFilter` in engine/renderer/src/layers/VideoRegion.tsx): the constants MUST match.
"""

from __future__ import annotations

import tomllib
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from importlib import resources
from typing import TYPE_CHECKING, Any

from copycut_schema.validate import AUTO_LOOKS

if TYPE_CHECKING:
    from .colour import RGB, ClipStats
    from .grade import Correction, Light

TABLE_POINTS = 17  # tone-table resolution; the renderer interpolates linearly between points
LOOKS = tuple(sorted(AUTO_LOOKS))  # the schema validates these names

# Skin-tone mask: product of three soft ramps on sRGB values. MUST match LookFilter.
SKIN_RG = (20.0, -0.2)  # clamp(20 * (R - G) - 0.2): red above green (not foliage, sky, grey)
SKIN_GB = (15.0, 0.0)  # clamp(15 * (G - B)): green above blue (not pink, magenta, blue)
SKIN_RB = (-4.0, 2.4)  # clamp(2.4 - 4 * (R - B)): not strongly saturated orange (sunset, paint)


@dataclass(frozen=True, slots=True)
class LookFamily:
    contrast: float  # 0 = straight line, 1 = full smoothstep S-curve
    black_lift: float  # blacks raised to this (faded, filmic)
    rolloff: float  # whites lowered by this (soft highlights instead of clipping)
    shadow_tint: tuple[float, float, float]  # per-channel push in the shadows
    highlight_tint: tuple[float, float, float]  # per-channel push in the highlights
    saturation: float
    skin_protect: float  # 0-1: how much of the look is taken back on skin-coloured pixels


@dataclass(frozen=True, slots=True)
class LookConfig:
    families: dict[str, LookFamily]
    strength: float
    golden_share: float
    green_share: float
    flat_share: float
    hero_max_white: float
    hero_min_mid: float
    hero_max_mid: float
    match_strength: float
    match_max_change: float

    @classmethod
    def load(cls) -> LookConfig:
        text = resources.files("copycut_footage").joinpath("grade_config.toml").read_text()
        c = tomllib.loads(text)
        lk, fam = c["look"], c["looks"]
        families = {
            name: LookFamily(
                contrast=float(f["contrast"]),
                black_lift=float(f["black_lift"]),
                rolloff=float(f["rolloff"]),
                shadow_tint=_rgb(f["shadow_tint"]),
                highlight_tint=_rgb(f["highlight_tint"]),
                saturation=float(f["saturation"]),
                skin_protect=float(f["skin_protect"]),
            )
            for name, f in fam.items()
        }
        if set(families) != set(LOOKS):
            raise ValueError(f"grade_config.toml must define exactly the looks {LOOKS}")
        return cls(
            families=families,
            strength=float(lk["strength"]),
            golden_share=float(lk["golden_share"]),
            green_share=float(lk["green_share"]),
            flat_share=float(lk["flat_share"]),
            hero_max_white=float(c["hero"]["max_white"]),
            hero_min_mid=float(c["hero"]["min_mid"]),
            hero_max_mid=float(c["hero"]["max_mid"]),
            match_strength=float(c["match"]["strength"]),
            match_max_change=float(c["match"]["max_gain_change"]),
        )


def _rgb(v: Any) -> tuple[float, float, float]:
    r, g, b = (float(x) for x in v)
    return (r, g, b)


def _clamp01(x: float) -> float:
    return min(1.0, max(0.0, x))


def choose_look(clips: Sequence[tuple[ClipStats, Light]], cfg: LookConfig) -> str:
    """The Reel's DAYTIME look, from what its non-night clips are. Night clips always get the
    `night` look (`look_for`): a day look's warm highlights would turn night lights orange,
    and the night look would make daytime sand or skin orange."""
    day = [(s, light) for s, light in clips if light != "night"]
    if not day:
        return "clean_airy"
    n = len(day)
    lights = Counter(light for _, light in day)
    green = sum(s.green for s, _ in day) / n
    if lights["golden"] / n >= cfg.golden_share:
        return "golden_warm"
    if green >= cfg.green_share:
        return "lush_vivid"
    if lights["flat"] / n >= cfg.flat_share:
        return "muted_film"
    return "clean_airy"


def look_for(light: Light, day_look: str) -> str:
    return "night" if light == "night" else day_look


def pick_hero(clips: Sequence[tuple[ClipStats, Light]], cfg: LookConfig) -> int | None:
    """Index of the brightest well-exposed clip eligible for warmth matching."""
    from .grade import KEEPS_LIGHT

    ok = [
        (s.white, i)
        for i, (s, light) in enumerate(clips)
        if light not in KEEPS_LIGHT
        and s.white <= cfg.hero_max_white
        and cfg.hero_min_mid <= s.mid <= cfg.hero_max_mid
    ]
    return max(ok)[1] if ok else None


def match_to_hero(
    c: Correction, s: ClipStats, light: Light, hero: ClipStats, cfg: LookConfig
) -> Correction:
    """Pull the clip's highlight warmth (R - B) part of the way to the hero's, on top of its
    white balance. Golden hour, blue hour and night keep their own light."""
    from .grade import KEEPS_LIGHT, Correction

    if light in KEEPS_LIGHT:
        return c
    shift = cfg.match_strength * (hero.warmth - s.warmth) / 2
    shift = max(-cfg.match_max_change, min(cfg.match_max_change, shift))
    r, g, b = c.gains
    return Correction((r * (1 + shift), g, b * (1 - shift)), c.scale, c.offset, c.gamma)


def tone_tables(f: LookFamily) -> dict[str, list[float]]:
    """Per-channel tone curves: S-curve contrast, lifted blacks, rolled-off whites, then the
    shadow/highlight tint (cool shadows + warm highlights is the classic split tone)."""
    tables: dict[str, list[float]] = {"r": [], "g": [], "b": []}
    for k in range(TABLE_POINTS):
        x = k / (TABLE_POINTS - 1)
        y = (1 - f.contrast) * x + f.contrast * (3 * x * x - 2 * x * x * x)
        y = f.black_lift + (1 - f.black_lift - f.rolloff) * y
        for ch, key in enumerate("rgb"):
            tint = f.shadow_tint[ch] * (1 - y) ** 2 + f.highlight_tint[ch] * y**2
            tables[key].append(round(_clamp01(y + tint), 4))
    return tables


def look_effect(name: str, f: LookFamily, strength: float) -> dict[str, Any]:
    return {
        "type": "color_grade",
        "params": {
            "look": name,
            "strength": strength,
            "curves": tone_tables(f),
            "saturation": f.saturation,
            "skinProtect": f.skin_protect,
        },
    }


def skin_mask(r: float, g: float, b: float) -> float:
    """0-1: how skin-coloured a pixel is. MUST match the renderer's SVG mask."""
    a1 = _clamp01(SKIN_RG[0] * (r - g) + SKIN_RG[1])
    a2 = _clamp01(SKIN_GB[0] * (g - b) + SKIN_GB[1])
    a3 = _clamp01(SKIN_RB[1] + SKIN_RB[0] * (r - b))
    return a1 * a2 * a3


def _table(v: float, t: Sequence[float]) -> float:
    """SVG feFuncX type="table": linear interpolation between evenly spaced points."""
    n = len(t) - 1
    k = min(n - 1, int(v * n))
    return t[k] + (v * n - k) * (t[k + 1] - t[k])


def apply_look(px: RGB, params: dict[str, Any]) -> RGB:
    """Pure: one corrected pixel through a color_grade look, exactly as the renderer does it
    (strength-scaled tables → saturate matrix → skin-weighted blend back to the input)."""
    st = float(params["strength"])
    r, g, b = px
    curved = [
        _table(v, [(1 - st) * (i / (len(t) - 1)) + st * y for i, y in enumerate(t)])
        for v, t in zip(px, (params["curves"][c] for c in "rgb"), strict=True)
    ]
    s = 1 + st * (float(params["saturation"]) - 1)
    cr, cg, cb = curved
    sat = (
        _clamp01((0.213 + 0.787 * s) * cr + (0.715 - 0.715 * s) * cg + (0.072 - 0.072 * s) * cb),
        _clamp01((0.213 - 0.213 * s) * cr + (0.715 + 0.285 * s) * cg + (0.072 - 0.072 * s) * cb),
        _clamp01((0.213 - 0.213 * s) * cr + (0.715 - 0.715 * s) * cg + (0.072 + 0.928 * s) * cb),
    )
    keep = 1 - float(params["skinProtect"]) * skin_mask(r, g, b)
    lr, lg, lb = (keep * lv + (1 - keep) * ov for lv, ov in zip(sat, px, strict=True))
    return (lr, lg, lb)
