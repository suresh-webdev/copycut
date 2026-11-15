from aurashot_eval.cuts import score_cuts


def test_perfect() -> None:
    s = score_cuts([10, 50, 90], [10, 50, 90])
    assert (s.recall_within_tol, s.false_cut_rate) == (1.0, 0.0)


def test_off_by_one_counts_off_by_two_does_not() -> None:
    s = score_cuts([10, 50], [11, 52])
    assert s.hits == 1
    assert s.false_cut_rate == 0.5


def test_one_prediction_cannot_match_two_cuts() -> None:
    s = score_cuts([10, 11], [10])
    assert s.hits == 1
    assert s.recall_within_tol == 0.5


def test_empty() -> None:
    assert score_cuts([], []).recall_within_tol == 1.0
    assert score_cuts([5], []).recall_within_tol == 0.0
