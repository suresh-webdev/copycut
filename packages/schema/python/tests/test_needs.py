"""Slot needs (ADR 0004): derived from the slot's edits, plus `signature.needs`."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from copycut_schema import check_project
from copycut_schema.needs import slot_needs, text_box

REPO = Path(__file__).resolve().parents[4]


@pytest.fixture
def doc() -> dict[str, Any]:
    data: dict[str, Any] = json.loads((REPO / "templates/himachal_v1.json").read_text())
    return data


def _layer(doc: dict[str, Any], layer_id: str) -> dict[str, Any]:
    return next(la for la in doc["layers"] if la["id"] == layer_id)


def test_a_cut_out_needs_a_separable_subject_of_its_kind(doc: dict[str, Any]) -> None:
    assert slot_needs(doc, _layer(doc, "hero")) == {
        "subject": {"kind": "person", "separable": True}
    }
    assert slot_needs(doc, _layer(doc, "feat_04"))["subject"] == {
        "kind": "people", "separable": True
    }  # fmt: skip


def test_text_above_the_slot_is_kept_clear_in_the_slots_units(doc: dict[str, Any]) -> None:
    clear = slot_needs(doc, _layer(doc, "mont_01"))["keepClear"]
    assert len(clear) == 4  # the title and the three tag words
    title = clear[0]
    box = _layer(doc, "mont_01")["geometry"]["keyframes"][0]  # band y 0.289-0.711
    cy = box["y"] + (title["y"] + title["h"] / 2) * box["h"]
    assert cy == pytest.approx(_layer(doc, "title_main")["position"]["y"], abs=0.01)
    assert title["w"] > 0.5 and all(0 <= c[k] <= 1 for c in clear for k in "xywh")


def test_text_only_counts_on_screen_and_in_front(doc: dict[str, Any]) -> None:
    assert slot_needs(doc, _layer(doc, "hero")).get("keepClear") is None  # title starts later
    for la in doc["layers"]:
        if la["type"] == "text":
            la["zIndex"] = -1  # behind the footage: covers nothing
    assert "keepClear" not in slot_needs(doc, _layer(doc, "mont_01"))


def test_signature_needs_add_to_what_the_edits_imply(doc: dict[str, Any]) -> None:
    hero = _layer(doc, "hero")
    hero["slot"]["signature"]["needs"] = {
        "subject": {"kind": "people"},
        "keepClear": [{"x": 0, "y": 0, "w": 1, "h": 0.2}],
    }
    hero["slot"]["signature"]["role"] = "opener"
    assert check_project(doc) == []
    needs = slot_needs(doc, hero)
    assert needs["subject"] == {"kind": "people", "separable": True}  # still cut out
    assert needs["keepClear"] == [{"x": 0, "y": 0, "w": 1, "h": 0.2}]
    hero["slot"]["signature"]["role"] = "hero"
    assert check_project(doc)  # not a role


def test_text_box_grows_with_letters_lines_and_spacing() -> None:
    base = {"text": "GOA", "position": {"x": 0.5, "y": 0.5}, "style": {"sizeRel": 0.05}}
    _, _, w3, h1 = text_box(base, 1080, 1920)
    _, _, w6, _ = text_box({**base, "text": "GOAGOA"}, 1080, 1920)
    _, _, _, h2 = text_box({**base, "text": "GOA\nGOA"}, 1080, 1920)
    _, _, ws, _ = text_box({**base, "style": {"sizeRel": 0.05, "letterSpacing": 0.4}}, 1080, 1920)
    _, _, wy, hy = text_box({**base, "style": {"sizeRel": 0.05, "scaleY": 1.8}}, 1080, 1920)
    assert w6 > w3 and h2 > h1 and ws > w3
    assert wy == w3 and hy > h1  # a vertical stretch makes it taller, not wider
    pinned = {**base, "pin": {"rect": {"x": 0.4, "y": 0.45, "w": 0.2, "h": 0.1}, "keyframes": [
        {"tMs": 0, "corners": [[0.7, 0.5], [0.9, 0.5], [0.9, 0.8], [0.7, 0.7]]},
        {"tMs": 100, "corners": [[0.68, 0.5], [0.9, 0.5], [0.9, 0.82], [0.7, 0.7]]},
    ]}}  # fmt: skip
    assert text_box(pinned, 1080, 1920) == pytest.approx((0.66, 0.48, 0.26, 0.36))
