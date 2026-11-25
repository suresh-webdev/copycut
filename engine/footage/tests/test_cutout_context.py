"""Which title a cut-out's subject stands in front of, and whether a user's subject does too."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from copycut_footage.cutout_context import covered_title, on_screen, title_fit
from copycut_footage.describe import Box

REPO = Path(__file__).resolve().parents[3]


def _template(name: str) -> dict[str, Any]:
    doc: dict[str, Any] = json.loads((REPO / f"templates/{name}.json").read_text("utf-8"))
    return doc


def _layer(doc: dict[str, Any], layer_id: str) -> dict[str, Any]:
    return next(la for la in doc["layers"] if la["id"] == layer_id)


def test_the_title_behind_a_subject_comes_from_the_reference_subject_box() -> None:
    v32 = _template("travel_v32")
    target = covered_title(v32, _layer(v32, "intro_foreground"))
    assert target is not None and target[0].label.startswith("vlog_") and target[1] > 0.1
    v8 = _template("travel_v8")  # corner labels beside the silhouette, not behind it
    assert covered_title(v8, _layer(v8, "jeep_stop_silhouette")) is None


def test_a_subject_standing_below_the_title_does_not_count() -> None:
    """v32's opener: a big enough person below "VLOG 002" never showed the title behind them."""
    v32 = _template("travel_v32")
    cut = _layer(v32, "intro_foreground")
    place = on_screen(cut, 16 / 9, 16 / 9, None)
    fits = title_fit(covered_title(v32, cut), place, 0.5)
    assert fits is not None
    assert fits(Box("man", 0.35, 0.25, 0.6, 1.0))  # in front of the title, like the reference
    assert not fits(Box("man", 0.55, 0.62, 0.75, 1.0))  # below it
    assert title_fit(None, place, 0.5) is None


def test_covering_means_the_letters_not_the_padding_around_them() -> None:
    """v22: a head just under "JAPAN" overlapped its padded box but no letter."""
    v22 = _template("travel_v22")
    cut = _layer(v22, "title_foreground")
    fits = title_fit(covered_title(v22, cut), on_screen(cut, 16 / 9, 16 / 9, None), 0.5)
    assert fits is not None
    assert not fits(Box("woman", 0.2, 0.42, 0.45, 1.0))  # the render's subject
    assert fits(Box("woman", 0.25, 0.25, 0.55, 1.0))  # where the reference's stands
