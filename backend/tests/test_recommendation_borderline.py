"""Borderline support regressions replay scores without network or database calls."""

import pytest
from api.recommendation.ranking import (
    judgment_status,
    order_candidates,
    supporting_topics,
)


@pytest.mark.parametrize(
    "score,confidence,supported,expected",
    [
        (1.61, 0.50, True, "supported_borderline"),
        (1.61, 0.49, True, "supported_borderline"),
        (1.61, 0.51, True, "supported_borderline"),
        (1.50, 0.90, True, "supported_borderline"),
        (1.499, 0.90, True, "confident_low_match"),
        (1.799, 0.90, True, "supported_borderline"),
        (1.80, 0.90, True, "confident_match"),
        (1.61, 0.50, False, "confident_low_match"),
        (0.71, 0.41, False, "uncertain_fallback"),
        (0.71, 0.90, True, "confident_low_match"),
    ],
)
def test_borderline_band_preserves_main_threshold_and_exploration(
    score, confidence, supported, expected
):
    assert judgment_status(score, confidence, supported=supported) == expected


def test_topic_support_ignores_price_audience_and_handles_case():
    assert supporting_topics(
        ["Free", "Student", "TECH", "Art"], ["free", "student", "tech"]
    ) == ["TECH"]
    assert supporting_topics(["Free", "Student"], ["Free", "Student"]) == []
    assert supporting_topics(["Tech"], ["Art", "Culture"]) == []


def test_confident_matches_precede_borderline_then_uncertain_within_schedule_tier():
    scores = {1: (1.61, 0.5), 2: (0.71, 0.41), 3: (3.7, 0.74), 4: (1.7, 0.9)}
    assert order_candidates([1, 2, 3, 4], scores, 4, supported_ids={1, 4}) == [
        3,
        4,
        1,
        2,
    ]
    assert order_candidates([1, 2, 3, 4], scores, 1, supported_ids={1, 4}) == [3]
    assert order_candidates(
        [4, 1], {4: (1.61, 0.5), 1: (1.61, 0.5)}, 2, supported_ids={1, 4}
    ) == [4, 1]


@pytest.mark.parametrize(
    "profile,rows,expected_before,expected_after",
    [
        (
            "tech-wellness",
            [
                (327, 1.61, 0.50, "fits", ["Tech"]),
                (45, 0.71, 0.41, "fits", []),
                (68, 0.58, 0.52, "unknown", []),
                (73, 0.58, 0.52, "unknown", []),
                (74, 0.52, 0.58, "unknown", []),
                (223, 0.46, 0.62, "conflicts", []),
                (345, 0.83, 0.60, "fits", []),
                (103, 0.35, 0.72, "conflicts", []),
                (304, 0.28, 0.77, "conflicts", []),
            ],
            [45],
            [327, 45],
        ),
        (
            "art-culture",
            [
                (327, 2.10, 0.48, "conflicts", []),
                (68, 3.88, 0.92, "unknown", ["Art", "Culture"]),
                (73, 3.82, 0.82, "unknown", ["Art", "Culture"]),
                (74, 3.87, 0.89, "unknown", ["Art", "Culture"]),
                (45, 1.88, 0.48, "conflicts", []),
                (223, 3.70, 0.74, "fits", ["Art", "Culture"]),
                (345, 1.34, 0.56, "conflicts", []),
                (103, 1.29, 0.53, "unknown", []),
                (304, 2.39, 0.48, "fits", ["Culture"]),
            ],
            [223, 304, 68, 74, 73, 327, 45],
            [223, 304, 68, 74, 73, 327, 45],
        ),
    ],
)
def test_recorded_score_regressions_for_contrasting_profiles(
    profile, rows, expected_before, expected_after
):
    """Anonymised observed judgments are policy examples, not independent quality labels."""
    ids = [row[0] for row in rows]
    scores = {row[0]: (row[1], row[2]) for row in rows}
    priorities = {
        row[0]: {"fits": 0, "unknown": 1, "conflicts": 2}[row[3]] for row in rows
    }
    supported = {
        row[0] for row in rows if row[3] == "fits" and supporting_topics(row[4], row[4])
    }
    assert (
        order_candidates(ids, scores, 10, priorities=priorities) == expected_before
    ), profile
    assert (
        order_candidates(
            ids, scores, 10, priorities=priorities, supported_ids=supported
        )
        == expected_after
    ), profile


@pytest.mark.parametrize(
    "score,confidence", [(float("nan"), 0.5), (1.6, float("inf")), (5, 0.5), (1.6, -1)]
)
def test_support_cannot_rescue_malformed_judgments(score, confidence):
    with pytest.raises(ValueError):
        judgment_status(score, confidence, supported=True)
