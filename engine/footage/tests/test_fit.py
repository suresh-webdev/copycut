"""Needs-first fit (ADR 0004): a window is judged on what the slot's edits need, from the clip's
stored descriptions."""

from __future__ import annotations

import pytest

from copycut_footage.config import MatchConfig
from copycut_footage.describe import Box, Description
from copycut_footage.fit import has_detail, in_window, needs_fit, subject_fit, to_slot

LAB = MatchConfig.load().labels
PERSON_CENTRE = Box("person", 0.4, 0.3, 0.6, 0.9)  # 12 % of the frame, centred
PERSON_SMALL = Box("man", 0.48, 0.5, 0.52, 0.6)  # 0.4 %: background detail
FACE = Box("human face", 0.45, 0.3, 0.55, 0.4)  # never used
BOAT = Box("boat", 0.1, 0.6, 0.5, 0.9)


def _d(t: int, *boxes: Box) -> Description:
    return Description(t, "", list(boxes))


def test_window_uses_its_own_frames_else_the_nearest() -> None:
    descs = [_d(0), _d(2000), _d(4000)]
    assert [d.t_ms for d in in_window(descs, 1500, 4500)] == [2000, 4000]
    assert [d.t_ms for d in in_window(descs, 2500, 2900)] == [2000]
    assert in_window([], 0, 1000) == []


def test_required_detail_needs_evidence_through_the_window() -> None:
    terms = frozenset({"eye", "eyes"})
    crowd = Description(500, "A crowd on a street with a sign advertising eyeglasses", [])
    eye = Description(0, "A close view of an Eye", [])
    assert has_detail([eye, crowd], terms)
    assert not has_detail([eye, crowd, Description(1000, "Street scene", [])], terms)
    assert not has_detail([crowd], terms)
    assert not has_detail([], terms)


def test_a_cut_out_needs_a_big_enough_person() -> None:
    need = {"subject": {"kind": "person", "separable": True}}
    assert needs_fit(need, [_d(0, PERSON_CENTRE)], 0.56, 0.56, LAB) == 1.0
    assert needs_fit(need, [_d(0, PERSON_SMALL), _d(1, BOAT)], 0.56, 0.56, LAB) == 0.0
    assert needs_fit(need, [_d(0, PERSON_CENTRE), _d(1, FACE)], 0.56, 0.56, LAB) == 0.5
    people = {"subject": {"kind": "people"}}
    two = Box("woman", 0.65, 0.3, 0.85, 0.9)
    assert needs_fit(people, [_d(0, PERSON_CENTRE, two)], 0.56, 0.56, LAB) == 1.0
    assert needs_fit(people, [_d(0, PERSON_CENTRE)], 0.56, 0.56, LAB) == 0.0


def test_the_subject_stays_out_from_under_the_title() -> None:
    title = {"keepClear": [{"x": 0.0, "y": 0.45, "w": 1.0, "h": 0.2}]}  # a band mid-frame
    low = Box("person", 0.4, 0.7, 0.6, 0.95)
    assert needs_fit(title, [_d(0, low)], 0.56, 0.56, LAB) == 1.0
    assert needs_fit(title, [_d(0, PERSON_CENTRE)], 0.56, 0.56, LAB) == pytest.approx(
        2 / 3
    )  # a third covered
    assert needs_fit(title, [_d(0)], 0.56, 0.56, LAB) == 1.0  # nothing to cover
    assert needs_fit({}, [_d(0, low)], 0.56, 0.56, LAB) is None  # nothing needed
    assert needs_fit(title, [], 0.56, 0.56, LAB) is None  # not described


def test_cover_crop_maps_footage_into_the_slot() -> None:
    # landscape footage (16:9) in a 9:16 slot: only the middle 0.316 of the width shows
    centre = to_slot(Box("person", 0.45, 0.2, 0.55, 0.8), 9 / 16, 16 / 9)
    assert centre.x0 == pytest.approx(0.342, abs=1e-3) and centre.x1 == pytest.approx(
        0.658, abs=1e-3
    )
    edge = to_slot(Box("person", 0.0, 0.2, 0.1, 0.8), 9 / 16, 16 / 9)
    assert edge.x1 < 0  # cropped away
    tall = to_slot(Box("person", 0.4, 0.0, 0.6, 0.5), 1.0, 9 / 16)  # portrait in a square
    assert tall.y0 < 0 and tall.x0 == 0.4


def test_reference_subject_is_a_soft_preference() -> None:
    assert subject_fit("person", [_d(0, PERSON_CENTRE), _d(1)], LAB) == 0.5
    assert subject_fit("scenery", [_d(0, PERSON_SMALL)], LAB) == 1.0  # a tiny walker is fine
    assert subject_fit("scenery", [_d(0, PERSON_CENTRE)], LAB) == 0.0
    assert subject_fit("vehicle", [_d(0, BOAT)], LAB) == 1.0
    assert subject_fit("object", [_d(0, FACE)], LAB) == 0.0  # faces never count
    assert subject_fit("text", [_d(0, BOAT)], LAB) is None
    assert subject_fit("person", [], LAB) is None


def test_the_crop_follows_the_subject_and_stays_in_the_frame() -> None:
    """Landscape footage in a 9:16 slot shows a third of its width: that third is where the
    subject is, not always the middle."""
    from copycut_footage.fit import subject_crop

    left = [_d(t, Box("person", 0.05, 0.2, 0.2, 0.9)) for t in (0, 1, 2)]
    crop = subject_crop(left, "person", 9 / 16, 16 / 9, LAB, 0.03)
    assert crop is not None and crop["x"] == 0.0 and crop["w"] == pytest.approx(0.3164, abs=1e-3)
    mid = [_d(0, PERSON_CENTRE)]
    assert subject_crop(mid, "person", 9 / 16, 16 / 9, LAB, 0.03) is None  # centre is right
    assert subject_crop(left, "person", 16 / 9, 16 / 9, LAB, 0.03) is None  # same shape
    assert subject_crop([_d(0)], "person", 9 / 16, 16 / 9, LAB, 0.03) is None  # nobody there
    outlier = [*left, _d(9, Box("person", 0.8, 0.2, 0.95, 0.9))]  # one odd frame
    assert subject_crop(outlier, "person", 9 / 16, 16 / 9, LAB, 0.03) == crop
    low = [_d(0, Box("person", 0.4, 0.75, 0.6, 0.98))]  # portrait clip in a square slot
    tall = subject_crop(low, "any", 1.0, 9 / 16, LAB, 0.03)
    assert tall is not None and tall["y"] + tall["h"] == pytest.approx(1.0, abs=1e-3)


def test_an_ending_suits_a_sunset_not_a_road() -> None:
    """A trip Reel ended on a road and felt unfinished."""
    from copycut_footage.fit import role_fit

    words = MatchConfig.load().role_words
    sunset = [Description(0, "a sunset over the sea", [])]
    road = [Description(0, "a car driving on a road", [])]
    plain = [Description(0, "a man holding a cup", [])]
    assert role_fit("closer", sunset, words) == 1.0
    assert role_fit("closer", road, words) == 0.0
    assert role_fit("closer", plain, words) == 0.5
    assert role_fit("closer", sunset + road, words) == 0.5
    assert role_fit(None, sunset, words) is None and role_fit("closer", [], words) is None


def test_a_clip_whose_people_are_wider_than_tall_is_sideways() -> None:
    from copycut_footage.fit import sideways

    upright = [_d(t, Box("person", 0.4, 0.1, 0.6, 0.9)) for t in range(3)]  # w/h 0.25
    on_its_side = [_d(t, Box("person", 0.1, 0.4, 0.9, 0.6)) for t in range(3)]  # w/h 4
    assert not sideways(upright, LAB, 2, 1.5)
    assert sideways(on_its_side, LAB, 2, 1.5)
    assert not sideways(on_its_side[:1], LAB, 2, 1.5)  # one box is not enough to judge
    assert not sideways([_d(0, BOAT)], LAB, 2, 1.5)  # no people: not judged
