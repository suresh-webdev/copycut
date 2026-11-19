"""Global assignment of footage windows to slots (CLAUDE.md §5.2 step 5).

Beam search over the whole Reel, showcase slots first, not per-slot greedy: a window that is the
best for one slot may be needed more by another, the same footage should not be reused, one
file should not fill the Reel, no shot should look like one already used (the same view from
another moment or clip reads as repetition), and the Reel should not jump between unrelated
colours. Every pick
is one window of one asset, so the continuity rule holds by construction.
"""

from __future__ import annotations

from dataclasses import dataclass

import torch

from .candidates import Window
from .config import MatchConfig
from .scoring import WindowStats


@dataclass(frozen=True, slots=True)
class Candidate:
    window: Window
    score: float  # 0-1 fit to the slot on its own
    stats: WindowStats
    needs: float | None = None  # 0-1: the slot's needs met (fit.needs_fit); None = nothing to judge
    look: torch.Tensor | None = None  # unit SigLIP vector of the window's middle frame


@dataclass(frozen=True, slots=True)
class SlotSpec:
    slot_id: str
    length_ms: int
    start_ms: int = 0
    importance: float = 1.0  # [pace.importance]: holds count more and choose first


def _overlap_fraction(a: Window, b: Window) -> float:
    if a.asset_id != b.asset_id:
        return 0.0
    shared = min(a.out_ms, b.out_ms) - max(a.in_ms, b.in_ms)
    return max(0, shared) / max(1, a.out_ms - a.in_ms)


def _color_jump(a: WindowStats, b: WindowStats) -> float:
    """0-1: how different two consecutive picks look (brightness and warmth)."""
    return min(1.0, abs(a.luma - b.luma) / 120.0 + abs(a.warmth - b.warmth) / 40.0)


def _alike(
    picks: tuple[Candidate | None, ...], options: list[Candidate], cfg: MatchConfig
) -> list[float]:
    """0-1 per option: how much it looks like the most similar shot already in the Reel (cosine
    ramped from `look_from`, a similar place, to `look_full`, the same view). Measured on the
    trip footage: shots from different clips median 0.74 and 99% below 0.88; the same clip
    reused 0.95."""
    earlier = [p.look for p in picks if p is not None and p.look is not None]
    if not earlier:
        return [0.0] * len(options)
    seen = torch.stack(earlier)
    out = []
    for option in options:
        if option.look is None:
            out.append(0.0)
            continue
        cos = float((seen @ option.look).max())
        out.append(min(1.0, max(0.0, (cos - cfg.look_from) / (cfg.look_full - cfg.look_from))))
    return out


def _listed_value(c: Candidate, seen: torch.Tensor | None, diversity: float) -> float:
    """A candidate's score less how much it looks like what is already on the list."""
    if seen is None or c.look is None or diversity == 0.0:
        return c.score
    return c.score - diversity * max(0.0, float((seen @ c.look).max()))


def shortlist(
    options: list[Candidate], k: int, per_asset: int, diversity: float = 0.0
) -> list[Candidate]:
    """Pure: `k` good AND different candidates, at most `per_asset` windows from one file.
    Greedy: each next pick maximises its score minus `diversity` x its highest look similarity
    to the picks already on the list (windows without a look count as unlike). Without the file
    cap one sharp clip filled 66 of 76 slots; without the look term every place on a slot's list
    could be the same view, and the global variety penalty had nothing else to choose."""
    picked: list[Candidate] = []
    per: dict[str, int] = {}
    pool = sorted(options, key=lambda c: -c.score)
    while pool and len(picked) < k:
        looks = [p.look for p in picked if p.look is not None]
        seen = torch.stack(looks) if looks else None
        allowed = [c for c in pool if per.get(c.window.asset_id, 0) < per_asset]
        if not allowed:
            break
        best = max(allowed, key=lambda c: _listed_value(c, seen, diversity))
        picked.append(best)
        per[best.window.asset_id] = per.get(best.window.asset_id, 0) + 1
        pool.remove(best)
    return picked


def assign(
    slots: list[SlotSpec], candidates: dict[str, list[Candidate]], cfg: MatchConfig
) -> dict[str, Candidate | None]:
    """Best candidate per slot (None where a slot has no candidate at all). Slots are filled by
    importance, then timeline (an editor places the showcase shots first and fills the montage
    with the rest), and each slot's value counts by its importance. Colour jumps are judged
    against the nearest slot in the timeline that is already filled."""
    order = sorted(range(len(slots)), key=lambda i: (-slots[i].importance, slots[i].start_ms, i))
    neighbour: list[int | None] = []  # per step: the earlier step nearest to it in the timeline
    for k, i in enumerate(order):
        done = order[:k]
        near = min(done, key=lambda j: abs(slots[j].start_ms - slots[i].start_ms), default=None)
        neighbour.append(None if near is None else order.index(near))
    beam: list[tuple[float, tuple[Candidate | None, ...]]] = [(0.0, ())]
    for step, index in enumerate(order):
        slot = slots[index]
        options = shortlist(
            candidates.get(slot.slot_id, []), cfg.top_k, cfg.per_asset, cfg.shortlist_diversity
        )
        grown: list[tuple[float, tuple[Candidate | None, ...]]] = []
        for total, picks in beam:
            if not options:
                grown.append((total, (*picks, None)))
                continue
            near = neighbour[step]
            beside = picks[near] if near is not None else None
            alike = _alike(picks, options, cfg)
            for option, similar in zip(options, alike, strict=True):
                reuse = sum(
                    _overlap_fraction(option.window, p.window) for p in picks if p is not None
                )
                value = option.score - cfg.penalty_repeat_overlap * min(1.0, reuse)
                earlier = [p for p in picks if p is not None]
                if earlier:
                    same = sum(p.window.asset_id == option.window.asset_id for p in earlier)
                    value -= cfg.penalty_asset_share * same / len(earlier)
                if beside is not None:
                    value -= cfg.penalty_color_jump * _color_jump(beside.stats, option.stats)
                value -= cfg.penalty_similar_look * similar
                grown.append((total + slot.importance * value, (*picks, option)))
        grown.sort(key=lambda entry: -entry[0])
        beam = grown[: cfg.beam_width]
    best = beam[0][1]
    return {slots[index].slot_id: pick for index, pick in zip(order, best, strict=True)}
