"""Full cuts and the cuts the spike rule cannot see (`cuts.full_cuts`, `cuts.recovered_cuts`)."""

from __future__ import annotations

from collections.abc import Callable

from copycut_analyzer import cuts, layout
from copycut_analyzer.config import AnalyzerConfig

CFG = AnalyzerConfig.load()


def test_full_cuts_are_spikes_not_motion() -> None:
    band: list[layout.Band | None] = [(0, 10)] * 12
    fraction = [0, 0.02, 0.95, 0.03, 0.6, 0.55, 0.6, 0.97, 0.02, 0.4, 0.02, 0.02]
    #                    cut         fast motion ....  cut after motion    similar-looking cut
    assert cuts.full_cuts(fraction, band, CFG.cuts) == [2, 4, 7, 9]


def test_band_appearing_is_not_a_cut() -> None:
    band: list[layout.Band | None] = [None, (0, 10), (0, 10)]
    assert cuts.full_cuts([0.0, 1.0, 0.0], band, CFG.cuts) == []


def test_two_frame_montage_recovers_cuts_after_duplicates_and_flash_frames() -> None:
    held_changes = (1.0, 0.08, 0.0, 0.95, 0.05, 0.03, 1.0, 0.05, 0.0, 0.08)
    fraction = [0.0, 0.0, *(v for change in held_changes for v in (0.98, change))]
    band = [(0, 20)] * len(fraction)
    assert cuts.full_cuts(fraction, band, CFG.cuts) == list(range(2, len(fraction), 2))


def test_a_whip_ending_on_a_cut_is_a_cut_but_a_flash_ending_is_not() -> None:
    fraction = [0.0, 0.02, 0.95, 0.97, 0.96, 1.0, 0.3, 0.3, 0.02, 0.02]
    #                      whip starts ....  cut on its last frame
    band: list[layout.Band | None] = [(0, 10)] * len(fraction)
    found = cuts.full_cuts(fraction, band, CFG.cuts)
    assert found == [2]

    def pictures(step: float, across: float) -> Callable[[int, int], float]:
        """Frame 5 against the frame before it (`step`) and against any earlier one."""
        return lambda a, b: step if (a, b) == (5, 4) else across

    assert cuts.recovered_cuts(fraction, band, found, pictures(0.1, 0.2), CFG.cuts) == [2, 5]
    for same_picture in (0.95, -0.95):  # a light flash or a negative ending on that frame
        kept = pictures(same_picture, 0.2)
        assert cuts.recovered_cuts(fraction, band, found, kept, CFG.cuts) == [2]
    # something crossed the shot: the view before the run is back
    assert cuts.recovered_cuts(fraction, band, [], pictures(0.1, 0.95), CFG.cuts) == []
    # the frame after a found cut is never a second cut
    assert cuts.recovered_cuts(fraction, band, [2, 4], pictures(0.1, 0.2), CFG.cuts) == [2, 4]


def test_a_cut_inside_a_smear_on_both_sides_and_the_spikes_of_its_transition() -> None:
    fraction = [0.0, 0.02, 0.6, 0.7, 0.8, 0.9, 0.7, 0.6, 0.3, 0.6, 0.02, 0.02]
    #           subject arrives ^    smear ..  cut  .. clearing  ^ spikes again
    band: list[layout.Band | None] = [(0, 10)] * len(fraction)
    found = cuts.full_cuts(fraction, band, CFG.cuts)
    assert found == [2, 9]

    def pictures(*unlike: int) -> Callable[[int, int], float]:
        """Each frame shows the picture of the frame before, except the `unlike` ones."""
        return lambda a, b: 0.2 if a - b == 1 and a in unlike else 0.95

    # the picture changes on 5 and holds: 5 is the cut, 2 and 9 are its transition
    assert cuts.recovered_cuts(fraction, band, found, pictures(5), CFG.cuts) == [5]
    # the smear at its strongest makes 4 unlike 3 as well: still one cut, the last
    assert cuts.recovered_cuts(fraction, band, found, pictures(4, 5), CFG.cuts) == [5]
    # a streak that already holds a found cut gets no second one
    assert cuts.recovered_cuts(fraction, band, [3], pictures(3, 4, 5), CFG.cuts) == [3]
    # the picture never changes: nothing to add, and the found cuts stay
    assert cuts.recovered_cuts(fraction, band, found, pictures(), CFG.cuts) == found
    # a quiet frame between two cuts: the first is its own event
    calm = [*fraction[:3], 0.1, *fraction[4:]]
    assert cuts.recovered_cuts(calm, band, found, pictures(5), CFG.cuts) == [2, 5]


def test_a_cut_inside_busy_footage_breaks_the_picture_on_one_frame_only() -> None:
    fraction = [0.6, 0.6, 0.6, 0.6, 0.85, 0.6, 0.6, 0.6, 0.6, 0.6]
    #               busy footage ...  cut (no spike: 0.85 < 2 x 0.6)
    band: list[layout.Band | None] = [(0, 10)] * len(fraction)
    assert cuts.full_cuts(fraction, band, CFG.cuts) == []

    def pictures(*unlike: tuple[int, int]) -> Callable[[int, int], float]:
        """Frames 0-3 show one picture and 4- another; `unlike` pairs also differ. Moving
        footage keeps neighbours only 0.8 alike (v23's 405), under the smear rule's
        `lead_holds`, so only this rule sees the cut."""
        return lambda a, b: 0.1 if (a >= 4) != (b >= 4) or (a, b) in unlike else 0.8

    assert cuts.recovered_cuts(fraction, band, [], pictures(), CFG.cuts) == [4]
    # a flash: frame 4 alone differs, the old picture comes back on 5
    flash = lambda a, b: 0.1 if (a == 4) != (b == 4) else 0.8  # noqa: E731
    assert cuts.recovered_cuts(fraction, band, [], flash, CFG.cuts) == []
    # already broken up before it: not a single-frame break
    assert cuts.recovered_cuts(fraction, band, [], pictures((3, 2)), CFG.cuts) == []
    # too calm to be busy footage: left to the spike rule
    calm = [0.1, 0.1, 0.1, 0.1, 0.3, 0.1, 0.1, 0.1, 0.1, 0.1]
    assert cuts.recovered_cuts(calm, band, [], pictures(), CFG.cuts) == []


def test_a_cadence_fills_its_empty_beats_but_scattered_cuts_do_not() -> None:
    fraction = [0.0] + [0.4, 0.5, 0.45, 0.5] * 12
    band: list[layout.Band | None] = [(0, 10)] * len(fraction)

    def other(a: int, b: int) -> float:
        return 0.5

    found = [4, 8, 12, 20, 24, 28, 40]  # every 4 frames, three beats lost in the motion
    assert cuts.recovered_cuts(fraction, band, found, other, CFG.cuts) == list(range(4, 41, 4))
    # cuts 8 frames apart over the same motion: no gap is one period of any shared rhythm
    spread = [4, 12, 20, 28, 36, 44]
    assert cuts.recovered_cuts(fraction, band, spread, other, CFG.cuts) == spread
    # the picture holds on every beat but 16 (footage that stutters)
    assert cuts.recovered_cuts(
        fraction, band, found, lambda a, b: 0.5 if a == 16 else 1.0, CFG.cuts
    ) == sorted({*found, 16})
    # cuts also found on some half-beats do not turn the other half-beats into cuts
    halves = sorted({*range(4, 41, 4), 30, 34, 38})
    assert cuts.recovered_cuts(fraction, band, halves, other, CFG.cuts) == halves
    # a still beat (nothing changed there) breaks the chain
    fraction[16] = 0.01
    assert cuts.recovered_cuts(fraction, band, found, other, CFG.cuts) == found


def test_motion_with_duplicated_frames_does_not_trigger_montage_recovery() -> None:
    for between in (0.0, 0.85):
        fraction = [0.0, 0.0, *([0.98, between] * 12)]
        assert cuts.full_cuts(fraction, [(0, 20)] * len(fraction), CFG.cuts) == [2]
