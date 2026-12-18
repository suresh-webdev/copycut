import pytest

from copycut_eval.rise_blind_score import score

TRUTH = {"firstVisible": 25, "cut": 32, "settled": 38}


def report(*events):
    return {"reference": "clip.mp4", "localizedLeads": list(events)}


def test_reports_signed_errors_and_requires_each_marker_in_tolerance():
    shifted = {"firstVisible": 27, "cut": 32, "settled": 37}
    verdict, rows = score({"clip.mp4": TRUTH}, [report(shifted)], 2)
    assert verdict == "pass"
    assert rows[0]["frameError"] == {"firstVisible": 2, "cut": 0, "settled": -1}
    assert score({"clip.mp4": TRUTH}, [report(shifted)], 1)[1][0]["status"] == "timing_miss"


@pytest.mark.parametrize(
    ("truth", "predictions", "expected"),
    [
        (None, (), "clear"),
        (None, (TRUTH,), "false_alarm"),
        (TRUTH, (), "miss"),
        (TRUTH, (TRUTH, TRUTH), "extra_predictions"),
    ],
)
def test_negative_or_missing_or_extra_detection(truth, predictions, expected):
    verdict, rows = score({"clip.mp4": truth}, [report(*predictions)], 2)
    assert rows[0]["status"] == expected
    assert verdict == ("negative_only" if expected == "clear" else "fail")


def test_incomplete_or_duplicated_input_cannot_pass():
    with pytest.raises(ValueError, match="missing="):
        score({"clip.mp4": TRUTH}, [], 2)
    with pytest.raises(ValueError, match="duplicate"):
        score({"clip.mp4": TRUTH}, [report(TRUTH), report(TRUTH)], 2)
    with pytest.raises(ValueError, match="frame indices"):
        score({"clip.mp4": {"firstVisible": True}}, [report(TRUTH)], 2)


def test_a_clean_background_cut_can_also_be_the_settled_frame():
    clean = {**TRUTH, "settled": 32}
    assert score({"clip.mp4": clean}, [report(clean)], 0)[0] == "pass"


def test_whip_scores_matching_lag_against_visible_onset():
    labels = {"clip.mp4": {"firstVisible": 23, "cut": 31, "settled": 37}}
    rows = [
        {
            "reference": "clip.mp4",
            "whipLeads": [{"firstMatched": 25, "backgroundChange": 32, "settled": 37}],
        }
    ]
    verdict, clips = score(labels, rows, 2, detector="whip")
    assert verdict == "pass"
    assert clips[0]["frameError"] == {"firstVisible": 2, "cut": 1, "settled": 0}
    assert score(labels, rows, 1, detector="whip")[0] == "fail"
    with pytest.raises(ValueError, match="missing localizedLeads"):
        score(labels, rows, 2)


def test_whip_requires_a_positive_and_cannot_use_a_localized_report():
    labels = {"clip.mp4": None}
    assert (
        score(labels, [{"reference": "clip.mp4", "whipLeads": []}], 2, detector="whip")[0]
        == "negative_only"
    )
    with pytest.raises(ValueError, match="missing whipLeads"):
        score(labels, [report()], 2, detector="whip")
