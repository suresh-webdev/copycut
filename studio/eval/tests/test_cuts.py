from copycut_eval.cuts import score_cuts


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


def test_nearest_first_can_steal_the_only_match_for_the_next_cut() -> None:
    score = score_cuts([11, 10], [10, 9])
    assert score.hits == 2
    assert (score.recall_within_tol, score.false_cut_rate) == (1, 0)


def test_maximum_matches_agree_with_exhaustive_small_cases() -> None:
    from itertools import combinations_with_replacement

    def brute(truth: tuple[int, ...], preds: tuple[int, ...], tol: int) -> int:
        if not truth or not preds:
            return 0
        return max(
            [brute(truth[1:], preds, tol)]
            + [
                1 + brute(truth[1:], preds[:i] + preds[i + 1 :], tol)
                for i, pred in enumerate(preds)
                if abs(pred - truth[0]) <= tol
            ]
        )

    sequences = [
        frames for count in range(4) for frames in combinations_with_replacement(range(5), count)
    ]
    for truth in sequences:
        for preds in sequences:
            for tol in (0, 1, 2):
                assert score_cuts(list(truth), list(preds), tol).hits == brute(truth, preds, tol)
