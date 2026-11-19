"""Global assignment of footage windows to slots (CLAUDE.md §5.2 step 5).

Beam search over the whole Reel in timeline order, not per-slot greedy: a window that is the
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


def shortlist(options: list[Candidate], k: int, per_asset: int) -> list[Candidate]:
    """Pure: the best `k` candidates with at most `per_asset` windows from one file. Without the
    cap one sharp, steady clip filled every place in the shortlist (66 of 76 slots on the trip
    footage), and the spread penalty had nothing else to choose."""
    picked: list[Candidate] = []
    per: dict[str, int] = {}
    for c in sorted(options, key=lambda c: -c.score):
        if per.get(c.window.asset_id, 0) < per_asset:
            picked.append(c)
            per[c.window.asset_id] = per.get(c.window.asset_id, 0) + 1
        if len(picked) == k:
            break
    return picked


def assign(
    slots: list[SlotSpec], candidates: dict[str, list[Candidate]], cfg: MatchConfig
) -> dict[str, Candidate | None]:
    """Best candidate per slot (None where a slot has no candidate at all)."""
    beam: list[tuple[float, tuple[Candidate | None, ...]]] = [(0.0, ())]
    for slot in slots:
        options = shortlist(candidates.get(slot.slot_id, []), cfg.top_k, cfg.per_asset)
        grown: list[tuple[float, tuple[Candidate | None, ...]]] = []
        for total, picks in beam:
            if not options:
                grown.append((total, (*picks, None)))
                continue
            previous = next((p for p in reversed(picks) if p is not None), None)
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
                if previous is not None:
                    value -= cfg.penalty_color_jump * _color_jump(previous.stats, option.stats)
                value -= cfg.penalty_similar_look * similar
                grown.append((total + value, (*picks, option)))
        grown.sort(key=lambda entry: -entry[0])
        beam = grown[: cfg.beam_width]
    best = beam[0][1]
    return {slot.slot_id: pick for slot, pick in zip(slots, best, strict=True)}
