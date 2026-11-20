from __future__ import annotations

from itertools import pairwise

import pytest

from copycut_footage.colour import ClipStats
from copycut_footage.grade import Correction
from copycut_footage.look import (
    LOOKS,
    LookConfig,
    apply_look,
    choose_look,
    look_effect,
    look_for,
    match_to_hero,
    pick_hero,
    skin_mask,
    tone_tables,
)

CFG = LookConfig.load()


def _stats(**kw: object) -> ClipStats:
    base: dict[str, object] = {
        "black": 0.05, "mid": 0.45, "white": 0.9, "sat": 0.3, "warmth": 0.0, "neutral": None,
        "green": 0.0, "blue": 0.0,
    }  # fmt: skip
    return ClipStats(**{**base, **kw})  # type: ignore[arg-type]


@pytest.mark.parametrize("name", LOOKS)
def test_every_look_is_a_gentle_monotonic_curve(name: str) -> None:
    f = CFG.families[name]
    tables = tone_tables(f)
    for t in tables.values():
        assert all(b >= a for a, b in pairwise(t))  # no tone reversals (no solarising)
        assert t[0] <= 0.1 and t[-1] >= 0.9  # blacks stay dark, whites stay bright
    assert tables["r"][-1] >= tables["b"][-1]  # highlights never pushed blue
    assert 0.7 <= f.saturation <= 1.3 and 0 < f.skin_protect <= 1


def test_split_tone_warm_highlights_cool_shadows() -> None:
    t = tone_tables(CFG.families["golden_warm"])
    assert t["r"][-2] > t["b"][-2]  # warm highlights
    assert t["b"][2] > t["r"][2]  # cool shadows


@pytest.mark.parametrize(
    ("clips", "look"),
    [
        ([("night", {})] * 3 + [("day", {})], "clean_airy"),  # night clips don't vote
        ([("night", {})] * 3, "clean_airy"),
        ([("golden", {})] * 2 + [("day", {})] * 3, "golden_warm"),
        ([("day", {"green": 0.5})] * 3, "lush_vivid"),
        ([("flat", {})] * 3 + [("day", {})], "muted_film"),
        ([("day", {"blue": 0.4})] * 3, "clean_airy"),
        ([], "clean_airy"),
    ],
)
def test_choose_look(clips: list[tuple[str, dict[str, float]]], look: str) -> None:
    graded = [(_stats(**kw), light) for light, kw in clips]
    assert choose_look(graded, CFG) == look  # type: ignore[arg-type]


def test_hero_is_the_brightest_well_exposed_clip() -> None:
    clips = [
        (_stats(white=0.8), "day"),
        (_stats(white=0.95), "day"),
        (_stats(white=0.99), "day"),  # clipped
        (_stats(white=0.96, mid=0.1), "night"),
        (_stats(white=0.96, warmth=0.25), "golden"),
        (_stats(white=0.96, warmth=-0.25), "blue_hour"),
        (_stats(white=0.96, mid=0.8), "day"),  # over-exposed mids
    ]
    assert pick_hero(clips, CFG) == 1  # type: ignore[arg-type]
    assert pick_hero([(_stats(mid=0.1), "night")], CFG) is None
    assert pick_hero([(_stats(), "golden"), (_stats(), "blue_hour")], CFG) is None


def test_match_pulls_warmth_toward_the_hero_but_keeps_golden_light() -> None:
    c = Correction((1.0, 1.0, 1.0), 1.0, 0.0, 1.0)
    hero = _stats(warmth=0.1)
    cool = match_to_hero(c, _stats(warmth=-0.05), "day", hero, CFG)
    assert cool.gains[0] > 1.0 > cool.gains[2]
    assert all(abs(g - 1) <= CFG.match_max_change + 1e-9 for g in cool.gains)
    assert match_to_hero(c, _stats(warmth=0.3), "golden", hero, CFG) is c


@pytest.mark.parametrize(
    ("px", "is_skin"),
    [
        ((0.85, 0.65, 0.55), True),  # light skin
        ((0.45, 0.30, 0.22), True),  # dark skin
        ((0.6, 0.6, 0.6), False),  # grey
        ((0.3, 0.5, 0.2), False),  # foliage
        ((0.4, 0.6, 0.9), False),  # sky
        ((0.95, 0.45, 0.1), False),  # saturated sunset orange
        ((0.8, 0.5, 0.7), False),  # pink/magenta
    ],
)
def test_skin_mask(px: tuple[float, float, float], is_skin: bool) -> None:
    assert (skin_mask(*px) > 0.8) if is_skin else (skin_mask(*px) < 0.2)


def test_look_changes_skin_less_than_scenery_and_strength_zero_is_identity() -> None:
    params = look_effect("lush_vivid", CFG.families["lush_vivid"], 1.0)["params"]
    skin, leaf = (0.85, 0.65, 0.55), (0.3, 0.5, 0.2)

    def moved(px: tuple[float, float, float]) -> float:
        return sum(abs(a - b) for a, b in zip(apply_look(px, params), px, strict=True))

    assert moved(skin) < 0.5 * moved(leaf)
    zero = {**params, "strength": 0.0}
    assert apply_look(leaf, zero) == pytest.approx(leaf, abs=1e-9)


def test_night_clips_get_the_night_look_and_day_clips_the_reel_look() -> None:
    assert look_for("night", "golden_warm") == "night"
    assert look_for("golden", "golden_warm") == "golden_warm"
    assert look_for("day", "lush_vivid") == "lush_vivid"
