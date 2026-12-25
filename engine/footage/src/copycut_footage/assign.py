"""Global assignment of footage windows to slots (CLAUDE.md §5.2 step 5).

Beam search over the whole Reel, showcase slots first, not per-slot greedy: a window that is the
best for one slot may be needed more by another, the same footage should not be reused, one
file should not fill the Reel, no shot should look like one already used (the same view from
another moment or clip reads as repetition), and the Reel should not jump between unrelated
colours. Every pick
is one window of one asset, so the continuity rule holds by construction.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import torch

from .camera import Stabilization
from .candidates import Window
from .config import MatchConfig
from .cutout_context import places_clash
from .scoring import WindowStats


@dataclass(frozen=True, slots=True)
class Candidate:
    window: Window
    score: float  # 0-1 fit to the slot on its own
    stats: WindowStats
    needs: float | None = None  # 0-1: the slot's needs met (fit.needs_fit); None = nothing to judge
    look: torch.Tensor | None = None  # unit SigLIP vector of the window's middle frame
    start_look: torch.Tensor | None = None
    end_look: torch.Tensor | None = None
    scene: int | None = None
    crop: dict[str, float] | None = None
    stabilization: Stabilization | None = None
    motion_mismatch: str | None = None
    motion_error: float = 0.0
    interest: float | None = None
    entry_activity: float | None = None
    exit_activity: float | None = None
    editorial_bin: str | None = None
    places: tuple[tuple[str, str | None], ...] = ()  # cut-out id -> setting (tag_settings)


@dataclass(frozen=True, slots=True)
class SlotSpec:
    slot_id: str
    length_ms: int
    start_ms: int = 0
    importance: float = 1.0  # [pace.importance]: holds count more and choose first
    section: int | None = None
    previous: str | None = None  # slot at the outgoing side of this cut
    reference_relation: float | None = None
    cut_accent: float | None = None
    panel: bool = False
    reference_look: torch.Tensor | None = None
    clashes: tuple[tuple[str, str], ...] = ()  # (other slot, cut-out id): settings must suit
    same_clip_as: str | None = None  # the first shot of its group (schema `slot.sameClipAs`)


def _overlap_fraction(a: Window, b: Window, margin_ms: int = 0) -> float:
    """How much of `a` reuses `b`; windows within `margin_ms` of each other in the same clip
    count as the same moment (two 133 ms flashes 200 ms apart show one boat twice)."""
    if a.asset_id != b.asset_id:
        return 0.0
    shared = min(a.out_ms, b.out_ms) - max(a.in_ms, b.in_ms)
    if shared > 0:
        return shared / max(1, a.out_ms - a.in_ms)
    gap = -shared
    return 0.0 if margin_ms <= 0 or gap >= margin_ms else 1.0 - gap / margin_ms


def _fresh(option: Candidate, neighbors: list[Candidate], cfg: MatchConfig) -> bool:
    """Keep touching or simultaneous slots from replaying the same view."""
    for previous in neighbors:
        if _overlap_fraction(option.window, previous.window):
            return False
        if option.look is not None and previous.look is not None:
            near = _overlap_fraction(option.window, previous.window, cfg.repeat_margin_ms)
            threshold = cfg.look_from if near > 0 else cfg.look_full
            if float(option.look @ previous.look) >= threshold:
                return False
    return True


def _unused_window(option: Candidate, earlier: list[Candidate]) -> bool:
    return not any(_overlap_fraction(option.window, previous.window) > 0 for previous in earlier)


def _panel_fit(
    option: Candidate, panels: list[tuple[Candidate, float | None]], cfg: MatchConfig
) -> float | None:
    """Largest mismatch with a visible panel. None means a clearly unrelated pairing."""
    penalty = 0.0
    for other, target in panels:
        if other.look is None or option.look is None:
            continue
        actual = float(option.look @ other.look)
        if target is None:
            # With no reference, favor complementary views of the same scene.
            gap = max(0.0, cfg.scene_similarity - actual)
        else:
            if target >= cfg.scene_similarity and actual <= cfg.cos_low:
                return None
            gap = abs(target - actual)
        penalty = max(penalty, cfg.penalty_relation * gap)
    return penalty


def _color_jump(a: WindowStats, b: WindowStats) -> float:
    """0-1: how different two consecutive picks look (brightness and warmth)."""
    return min(1.0, abs(a.luma - b.luma) / 120.0 + abs(a.warmth - b.warmth) / 40.0)


def _look_matrix(options: list[Candidate]) -> torch.Tensor | None:
    example = next((c.look for c in options if c.look is not None), None)
    if example is None:
        return None
    zero = torch.zeros_like(example)
    return torch.stack([c.look if c.look is not None else zero for c in options])


def _view_repeats(
    options: list[Candidate], known: list[Candidate], looks: torch.Tensor, cfg: MatchConfig
) -> tuple[list[list[float]], list[int]]:
    """Detect repeated views even when the underlying source intervals are disjoint."""
    matrix = _look_matrix(options)
    if matrix is None:
        return [], [0] * len(options)
    pairs = (matrix @ looks.T).tolist()
    repeated = [
        sum(
            cos >= (cfg.same_take_similarity if p.window.asset_id == option.window.asset_id
                    else cfg.look_full)
            for cos, p in zip(similarities, known, strict=True)
        )
        for option, similarities in zip(options, pairs, strict=True)
    ]  # fmt: skip
    return pairs, repeated


def _same_moment(spec: SlotSpec, first: SlotSpec, lead: Candidate) -> Candidate | None:
    """The first shot's pick at the moment `spec` is on screen, if that is inside the first."""
    ahead = spec.start_ms - first.start_ms
    if ahead < 0 or ahead + spec.length_ms > first.length_ms:
        return None
    start = lead.window.in_ms + ahead
    return replace(lead, window=Window(lead.window.asset_id, start, start + spec.length_ms))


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
    looks = _look_matrix(options) if diversity else None
    similarities = torch.zeros(len(options))
    represented: set[tuple[int | None, str]] = set()
    pool = list(range(len(options)))
    while pool and len(picked) < k:
        allowed = [i for i in pool if per.get(options[i].window.asset_id, 0) < per_asset]
        if not allowed:
            break
        values = similarities.tolist()

        def rank(i: int, values: list[float] = values) -> float:
            option = options[i]
            group = (option.scene, option.editorial_bin)
            repeated = option.editorial_bin is not None and group in represented
            return option.score - diversity * (values[i] + 0.16 * repeated)

        best = max(allowed, key=rank)
        choice = options[best]
        picked.append(choice)
        if choice.editorial_bin is not None:
            represented.add((choice.scene, choice.editorial_bin))
        per[choice.window.asset_id] = per.get(choice.window.asset_id, 0) + 1
        pool.remove(best)
        if looks is not None and choice.look is not None:
            similarities = torch.maximum(similarities, looks @ choice.look)
    return picked


def assign(
    slots: list[SlotSpec], candidates: dict[str, list[Candidate]], cfg: MatchConfig
) -> dict[str, Candidate | None]:
    """Search whole music sections in showcase order and each section in timeline order."""
    sections: dict[int | None, float] = {}
    for spec in slots:
        sections[spec.section] = max(sections.get(spec.section, 0.0), spec.importance)
    order = sorted(range(len(slots)), key=lambda i: (
        -sections[slots[i].section], slots[i].section or 0,
        -slots[i].importance if slots[i].section is None else 0, slots[i].start_ms, i,
    ))  # fmt: skip
    steps = {slots[i].slot_id: step for step, i in enumerate(order)}
    edges: dict[int, list[tuple[int, bool, SlotSpec]]] = {}
    for step, index in enumerate(order):
        spec = slots[index]
        if spec.previous not in steps:
            continue
        prev = steps[spec.previous]
        late, early = max(step, prev), min(step, prev)
        edges.setdefault(late, []).append((early, step == late, spec))
    # Shots the reference took from one clip, by the step they are searched at.
    groups: dict[str, list[int]] = {}
    for spec in slots:
        groups.setdefault(spec.same_clip_as or spec.slot_id, []).append(steps[spec.slot_id])
    spans = {spec.slot_id: spec for spec in slots}
    section_steps: dict[int | None, list[int]] = {}
    beam: list[tuple[float, tuple[Candidate | None, ...]]] = [(0.0, ())]
    for step, index in enumerate(order):
        slot = slots[index]
        candidates_here = candidates.get(slot.slot_id, [])
        options = shortlist(candidates_here, cfg.top_k, cfg.per_asset, cfg.shortlist_diversity)
        in_section = section_steps.setdefault(slot.section, [])
        scene_options: dict[int, list[Candidate]] = {}
        active = {p.scene for _, picks in beam for j in in_section
                  if (p := picks[j]) is not None and p.scene is not None}  # fmt: skip
        for scene in active:
            local = [p for p in candidates_here if p.scene == scene]
            scene_options[scene] = shortlist(
                local, cfg.scene_run_length, cfg.scene_run_length, cfg.shortlist_diversity
            )
        # Compare only simultaneous panels. A butt cut can change location entirely.
        panel_targets = {}
        for j, prior_index in enumerate(order[:step]):
            prior = slots[prior_index]
            if not (slot.panel or prior.panel):
                continue
            if max(slot.start_ms, prior.start_ms) >= min(
                slot.start_ms + slot.length_ms, prior.start_ms + prior.length_ms
            ):
                continue
            panel_targets[j] = (
                float(slot.reference_look @ prior.reference_look)
                if slot.reference_look is not None and prior.reference_look is not None
                else None
            )
        grown: list[tuple[float, tuple[Candidate | None, ...]]] = []
        first = spans.get(slot.same_clip_as or "")
        for total, picks in beam:
            lead = picks[steps[first.slot_id]] if first and steps[first.slot_id] < step else None
            if first and lead and (shared := _same_moment(slot, first, lead)):
                grown.append((total + slot.importance * lead.score, (*picks, shared)))
                continue
            if not options:
                grown.append((total, (*picks, None)))
                continue
            history = [picks[j] for j in in_section]
            last = history[-1] if history else None
            current_scene = last.scene if last is not None else None
            run = 0
            for old in reversed(history):
                if old is None or old.scene != current_scene:
                    break
                run += 1
            used_scenes = {p.scene for p in history if p is not None and p.scene is not None}
            earlier = [p for p in picks if p is not None]
            local_ids = (
                {id(p) for p in history[-run:]} if run and current_scene is not None else set()
            )
            known_looks = [p for p in earlier if p.look is not None]
            local_choices = [p for scene in sorted(used_scenes) for p in scene_options[scene]]
            choices = list({id(p): p for p in (*options, *local_choices)}.values())
            # The reference came back to one clip here: keep to the clip its group already has.
            partners = [
                (slots[order[j]], p)
                for j in groups[slot.same_clip_as or slot.slot_id]
                if j < step and (p := picks[j]) is not None
            ]
            clip = partners[0][1].window.asset_id if partners else None
            joined = [p for p in candidates_here if p.window.asset_id == clip]
            if joined:
                # Another moment of it, in the reference's order, while the clip has one: a
                # better-scoring repeat or step back loses.
                unseen = [p for p in joined if _unused_window(p, [q for _, q in partners])]
                ordered = [
                    p for p in unseen
                    if all((p.window.in_ms > q.window.in_ms) == (slot.start_ms > other.start_ms)
                           for other, q in partners)
                ]  # fmt: skip
                choices = shortlist(ordered or unseen or joined, cfg.top_k, cfg.top_k, 0.0)
            neighbors = [
                p
                for i, p in zip(order[:step], picks, strict=True)
                if p is not None
                and slots[i].start_ms <= slot.start_ms + slot.length_ms
                and slot.start_ms <= slots[i].start_ms + slots[i].length_ms
            ]

            panels = [
                (other, target)
                for j, target in panel_targets.items()
                if (other := picks[j]) is not None
            ]
            if neighbors:
                # Cuts inside one clip look alike by design: only strangers must look new.
                own = {id(q) for _, q in partners} if joined else set()
                strangers = [p for p in neighbors if id(p) not in own]
                choices = [
                    p
                    for p in choices
                    if _fresh(p, strangers, cfg) and _panel_fit(p, panels, cfg) is not None
                ]
                if not choices:
                    choices = shortlist(
                        [
                            p
                            for p in candidates_here
                            if _fresh(p, neighbors, cfg) and _panel_fit(p, panels, cfg) is not None
                        ],
                        cfg.top_k,
                        cfg.per_asset,
                        cfg.shortlist_diversity,
                    )
                if not choices:
                    grown.append((total, (*picks, None)))
                    continue
            if joined and all(p.window.asset_id == joined[0].window.asset_id for p in choices):
                for option in choices:
                    reuse = sum(
                        _overlap_fraction(option.window, p.window, cfg.repeat_margin_ms)
                        for _, p in partners
                    )
                    value = option.score - cfg.penalty_repeat_overlap * min(1.0, reuse)
                    grown.append((total + slot.importance * value, (*picks, option)))
                continue
            if earlier and not all(_unused_window(p, earlier) for p in choices):
                # A shortlist can be crowded with slightly shifted versions of an earlier
                # shot. Search deeper before allowing an actual source interval to repeat.
                floor = max(p.score for p in choices) - cfg.penalty_repeat_overlap / 3
                unused = [p for p in choices if p.score >= floor and _unused_window(p, earlier)]
                if not unused:
                    unused = shortlist(
                        [
                            p for p in candidates_here if p.score >= floor
                            and _unused_window(p, earlier) and _fresh(p, neighbors, cfg)
                            and _panel_fit(p, panels, cfg) is not None
                        ],
                        cfg.top_k, cfg.per_asset, cfg.shortlist_diversity,
                    )  # fmt: skip
                choices = unused or choices
            pairs: list[list[float]] = []
            repeats_view = [0] * len(choices)
            reference_looks = _look_matrix(known_looks)
            if reference_looks is not None:
                pairs, repeats_view = _view_repeats(choices, known_looks, reference_looks, cfg)
                if any(repeats_view):
                    floor = max(p.score for p in choices) - cfg.novel_view_score_gap
                    if not any(
                        not repeated and p.score >= floor
                        for p, repeated in zip(choices, repeats_view, strict=True)
                    ):
                        choices_ids = {id(p) for p in choices}
                        deeper = [
                            p for p in candidates_here if id(p) not in choices_ids
                            and p.score >= floor and _unused_window(p, earlier)
                            and _fresh(p, neighbors, cfg) and _panel_fit(p, panels, cfg) is not None
                        ]  # fmt: skip
                        _, deeper_repeats = _view_repeats(deeper, known_looks, reference_looks, cfg)
                        fresh = shortlist(
                            [p for p, repeated in zip(deeper, deeper_repeats, strict=True)
                             if not repeated],
                            cfg.top_k, cfg.per_asset, cfg.shortlist_diversity,
                        )  # fmt: skip
                        if fresh:
                            choices.extend(fresh)
                            pairs, repeats_view = _view_repeats(
                                choices, known_looks, reference_looks, cfg
                            )
            for j, option in enumerate(choices):
                reuse = sum(
                    _overlap_fraction(option.window, p.window, cfg.repeat_margin_ms)
                    for p in picks
                    if p is not None
                )
                value = option.score - cfg.penalty_repeat_overlap * min(1.0, reuse)
                value -= _panel_fit(option, panels, cfg) or 0.0
                if option.editorial_bin in ("people", "action", "transit", "texture") and any(
                    p.editorial_bin == option.editorial_bin for p in neighbors
                ):
                    value -= 0.14
                recent = history[-4:]
                repeats = sum(
                    old is not None and old.window.asset_id == option.window.asset_id
                    for old in recent
                )
                value -= 0.16 * min(2, repeats)
                staying = current_scene is not None and option.scene == current_scene
                if earlier:
                    same = sum(
                        p.window.asset_id == option.window.asset_id
                        and (not staying or id(p) not in local_ids)
                        for p in earlier
                    )
                    value -= cfg.penalty_asset_share * same / len(earlier)
                if pairs:
                    highest = max(
                        (
                            cos
                            for cos, p in zip(pairs[j], known_looks, strict=True)
                            if not staying or id(p) not in local_ids or repeats_view[j]
                        ),
                        default=0.0,
                    )
                    similar = min(
                        1.0, max(0.0, (highest - cfg.look_from) / (cfg.look_full - cfg.look_from))
                    )
                    value -= cfg.penalty_similar_look * similar
                value -= cfg.penalty_similar_look * min(1.5, 0.7 * repeats_view[j])
                if current_scene is not None and option.scene is not None and not staying:
                    if slot.importance == cfg.importance["flash"]:
                        value -= cfg.penalty_scene_change * max(0.0, 1 - run / cfg.scene_run_length)
                    if option.scene not in used_scenes and len(used_scenes) >= cfg.scene_limit:
                        flash = slot.importance == cfg.importance["flash"]
                        value -= cfg.penalty_scene_limit * (1 if flash else 0.5)
                    if option.scene < current_scene:
                        value -= cfg.penalty_scene_reverse
                for neighbor_index, incoming, cut in edges.get(step, []):
                    beside = picks[neighbor_index]
                    if beside is None:
                        continue
                    value -= cfg.penalty_color_jump * _color_jump(beside.stats, option.stats)
                    a, b = (beside, option) if incoming else (option, beside)
                    reference = cut.reference_relation
                    if (
                        reference is not None
                        and a.end_look is not None
                        and b.start_look is not None
                    ):
                        value -= cfg.penalty_relation * abs(
                            float(a.end_look @ b.start_look) - reference
                        )
                    if (
                        cut.cut_accent is not None
                        and a.exit_activity is not None
                        and b.entry_activity is not None
                    ):
                        value -= (
                            cfg.penalty_motion_cut
                            * (1 - cut.cut_accent)
                            * abs(a.exit_activity - b.entry_activity)
                        )
                for paired, key in slot.clashes:
                    beside = picks[steps[paired]] if steps.get(paired, step) < step else None
                    if (
                        beside is not None
                        and beside.window.asset_id != option.window.asset_id
                        and places_clash(dict(option.places).get(key), dict(beside.places).get(key))
                    ):
                        value -= cfg.penalty_context  # that cut-out would be dropped
                grown.append((total + slot.importance * value, (*picks, option)))
        grown.sort(key=lambda entry: -entry[0])
        beam = grown[: cfg.beam_width]
        in_section.append(step)
    best = beam[0][1]
    chosen = {slots[index].slot_id: pick for index, pick in zip(order, best, strict=True)}
    # Linked shots on screen together are one picture seen twice (strip windows onto one clip):
    # the same moment and framing as the group's first shot, whatever the search gave them.
    for spec in slots:
        first = spans.get(spec.same_clip_as or "")
        lead = chosen.get(first.slot_id) if first else None
        if first and lead and (shared := _same_moment(spec, first, lead)):
            chosen[spec.slot_id] = shared
    return chosen
