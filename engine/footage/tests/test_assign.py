"""The global search over slots (assign.py): variety, reuse and empty slots."""

from __future__ import annotations

import torch

from copycut_footage.assign import Candidate, SlotSpec, assign, shortlist
from copycut_footage.candidates import Window
from copycut_footage.config import MatchConfig
from copycut_footage.scoring import WindowStats

CFG = MatchConfig.load()


def _stats(**kw: float) -> WindowStats:
    base = {"luma": 120.0, "sat": 50.0, "warmth": 0.0, "blur": 2.0, "motion": 0.5}
    return WindowStats(motion_spread=0.0, **{**base, **kw})


def test_assign_spreads_picks_over_files() -> None:
    def cand(asset: str, start: int, score: float) -> Candidate:
        return Candidate(Window(asset, start, start + 1000), score, _stats())

    slots = [SlotSpec(f"s{i}", 1000) for i in range(4)]
    options = {
        s.slot_id: [cand("a", 2000 * i, 0.9), cand("b", 2000 * i, 0.8)] for i, s in enumerate(slots)
    }
    picks = assign(slots, options, CFG)
    assets = [p.window.asset_id for p in picks.values() if p]
    assert assets.count("b") >= 1  # a slightly better file does not take every slot


def test_adjacent_slots_stay_empty_when_only_the_same_take_is_available() -> None:
    candidate = Candidate(Window("one", 0, 900), 0.9, _stats())
    slots = [SlotSpec("a", 900, 0), SlotSpec("b", 900, 900)]
    picks = assign(slots, {"a": [candidate], "b": [candidate]}, CFG)
    assert picks == {"a": candidate, "b": None}


def test_assign_does_not_reuse_the_same_footage() -> None:
    best = Candidate(Window("a", 0, 1000), 0.9, _stats())
    other = Candidate(Window("a", 5000, 6000), 0.8, _stats())
    slots = [SlotSpec("s1", 1000), SlotSpec("s2", 1000)]
    picks = assign(slots, {"s1": [best, other], "s2": [best, other]}, CFG)
    assert {p.window.in_ms for p in picks.values() if p} == {0, 5000}


def test_a_shot_that_looks_like_one_already_used_loses_to_a_different_one() -> None:
    """The same view twice (one clip reused, or one place filmed twice) reads as repetition."""
    beach = torch.nn.functional.normalize(torch.tensor([1.0, 0.0, 0.0]), dim=0)
    beach_again = torch.nn.functional.normalize(torch.tensor([0.98, 0.2, 0.0]), dim=0)
    forest = torch.nn.functional.normalize(torch.tensor([0.0, 0.0, 1.0]), dim=0)
    first = Candidate(Window("a", 0, 1000), 0.9, _stats(), look=beach)
    same_view = Candidate(Window("b", 0, 1000), 0.85, _stats(), look=beach_again)
    different = Candidate(Window("c", 0, 1000), 0.75, _stats(), look=forest)
    slots = [SlotSpec("s1", 1000), SlotSpec("s2", 1000)]
    picks = assign(slots, {"s1": [first], "s2": [same_view, different]}, CFG)
    assert picks["s2"] is different
    plain = [Candidate(c.window, c.score, c.stats) for c in (same_view, different)]
    no_looks = assign(slots, {"s1": [Candidate(first.window, 0.9, _stats())], "s2": plain}, CFG)
    assert no_looks["s2"] is plain[0]  # without looks only scores and the old penalties decide


def test_a_shortlist_is_good_and_different() -> None:
    """Every place on a slot's list could be the same view; the global search then had
    nothing different to pick."""
    v = lambda *x: torch.nn.functional.normalize(torch.tensor(x), dim=0)  # noqa: E731
    same = [
        Candidate(Window(f"a{i}", 0, 1000), 0.9 - i * 0.01, _stats(), look=v(1.0, 0.0, 0.01 * i))
        for i in range(4)
    ]
    other = Candidate(Window("b", 0, 1000), 0.8, _stats(), look=v(0.0, 1.0, 0.0))
    plain = shortlist([*same, other], 2, 2, diversity=0.0)
    varied = shortlist([*same, other], 2, 2, diversity=0.5)
    assert other not in plain and other in varied and same[0] in varied


def test_assign_reports_slots_without_candidates() -> None:
    only = Candidate(Window("a", 0, 1000), 0.9, _stats())
    picks = assign([SlotSpec("s1", 1000), SlotSpec("s2", 9000)], {"s1": [only], "s2": []}, CFG)
    assert picks["s1"] is only and picks["s2"] is None


def test_shots_the_reference_took_from_one_clip_are_filled_from_one_clip() -> None:
    def cand(asset: str, start: int, score: float) -> Candidate:
        return Candidate(Window(asset, start, start + 1000), score, _stats())

    options = [cand("a", 0, 0.8), cand("a", 3000, 0.8), cand("b", 0, 0.9), cand("c", 0, 0.9)]
    first, middle = SlotSpec("first", 1000, 0), SlotSpec("middle", 1000, 1000)
    back = SlotSpec("back", 1000, 2000, same_clip_as="first")
    lone = {"first": [options[0], options[1]], "middle": options, "back": options}
    picks = assign([first, middle, back], lone, CFG)
    assert picks["first"] and picks["back"] and picks["middle"]
    assert picks["back"].window.asset_id == picks["first"].window.asset_id == "a"
    # another moment of it, later as in the reference
    assert picks["back"].window.in_ms > picks["first"].window.in_ms
    assert picks["middle"].window.asset_id != "a"
    # touching cuts inside one clip may look alike (strangers may not)
    look = torch.nn.functional.normalize(torch.ones(4), dim=0)
    alike = [Candidate(Window("a", t, t + 1000), 0.8, _stats(), look=look) for t in (0, 3000)]
    cut = SlotSpec("cut", 1000, 1000, same_clip_as="first")
    jump = assign([first, cut], {"first": alike[:1], "cut": [*alike, options[2]]}, CFG)
    assert jump["cut"] is alike[1]
    # without the link the search spreads over the files
    free = assign([first, middle, SlotSpec("back", 1000, 2000)], lone, CFG)
    assert free["back"] and free["back"].window.asset_id != "a"
    # a clip with nothing left falls back to the ordinary search
    short = {"first": [options[0]], "middle": [options[2]], "back": [options[3]]}
    assert assign([first, middle, back], short, CFG)["back"] is options[3]


def test_linked_shots_on_screen_together_show_the_same_moment() -> None:
    def cand(asset: str, start: int, length: int, score: float) -> Candidate:
        return Candidate(Window(asset, start, start + length), score, _stats())

    first = SlotSpec("first", 1000, 0)
    window = SlotSpec("window", 600, 400, same_clip_as="first")  # appears 400 ms in
    after = SlotSpec("after", 600, 1000, same_clip_as="first")  # a return, not a window
    options = {
        "first": [cand("a", 2000, 1000, 0.8)],
        "window": [cand("b", 0, 600, 0.9), cand("a", 5000, 600, 0.7)],
        "after": [cand("a", 5000, 600, 0.7), cand("a", 2200, 600, 0.9)],
    }
    picks = assign([first, window, after], options, CFG)
    assert picks["window"] and picks["window"].window == Window("a", 2400, 3000)
    assert picks["after"] and picks["after"].window == Window("a", 5000, 5600)
