import pytest

from copycut_eval.footage import pair_preference, top3_hit_rate


def test_footage_hit_requires_same_asset_and_overlapping_interval() -> None:
    shot = {"assetId": "a", "inMs": 100, "outMs": 300}
    misses = [{**shot, "assetId": "b"}, {**shot, "inMs": 250, "outMs": 450}]
    assert top3_hit_rate({"s": [*misses, shot]}, {"s": [shot]}, 0.5) == 1
    assert top3_hit_rate({"s": [*misses, misses[0], shot]}, {"s": [shot]}, 0.5) == 0


def test_unrated_pairs_do_not_count_as_votes() -> None:
    assert (
        pair_preference({"01": "A", "02": "tie", "03": "A"}, {"01": "A", "02": "B", "03": "B"})
        == 0.5
    )
    with pytest.raises(ValueError, match="no blind pair votes"):
        pair_preference({}, {"01": "A"})
