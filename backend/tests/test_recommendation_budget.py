"""Budget policy and SQL parity tests; no database service or Jev requests."""

import math
from decimal import Decimal

import pytest
from api.recommendation.budget import (
    BUDGET_CAPS,
    budget_adjustment,
    budget_fit,
    budget_fit_expression,
    budget_status,
)
from api.recommendation.ranking import order_candidates
from sqlalchemy import create_engine, literal, select


@pytest.mark.parametrize(
    "budget,price,expected",
    [
        ("free", 0, 1),
        ("free", 10, 0),
        ("under_25", 10, 1),
        ("under_25", 25, 1),
        ("under_25", 50, 0.5),
        ("25_to_50", 10, 1),
        ("25_to_50", 100, 0.5),
        ("50_to_100", 20, 1),
        ("50_to_100", 100, 1),
        ("50_to_100", 125, 0.8),
        ("100_to_200", 400, 0.5),
        ("over_200", 1000, 1),
        ("over_200", 0, 1),
        (None, 0, 0.5),
        (None, 1000, 0.5),
        ("unknown", 10, 0.5),
        ("free", None, 0.5),
        ("under_25", -1, 0.5),
        ("under_25", float("nan"), 0.5),
        ("under_25", float("inf"), 0.5),
        ("under_25", Decimal("12.50"), 1),
    ],
)
def test_affordability_is_soft_bounded_and_has_no_price_floor(budget, price, expected):
    assert budget_fit(price, budget) == pytest.approx(expected)
    assert -0.125 <= budget_adjustment(price, budget) <= 0.125
    if budget is None:
        assert budget_adjustment(price, budget) == 0


@pytest.mark.parametrize("budget", [*BUDGET_CAPS, None])
@pytest.mark.parametrize(
    "price", [None, -1, 0, 10, 25, 50, 100, 125, 200, 1000, math.inf]
)
def test_sql_retrieval_and_python_final_fit_agree(budget, price):
    engine = create_engine("sqlite://")
    value = select(literal(price).label("price")).subquery()
    with engine.connect() as connection:
        actual = connection.scalar(select(budget_fit_expression(value.c.price, budget)))
    assert float(actual) == pytest.approx(budget_fit(price, budget))
    engine.dispose()


def test_unknown_and_invalid_price_are_not_labelled_free_or_over_budget():
    assert budget_status(None, "free") == "unknown_price"
    assert budget_status(-1, "under_25") == "invalid_price"
    assert budget_status(0, None) == "no_preference"
    assert budget_status(200, "under_25") == "above_budget"
    assert budget_status(0, "50_to_100") == "within_budget"


def test_budget_reorders_nearby_matches_but_preserves_relevance_and_schedule_tiers():
    scores = {1: (3, 0.9), 2: (3.1, 0.9), 3: (4, 0.9), 4: (1, 0.9), 5: (1.6, 0.8)}
    adjustments = {
        1: budget_adjustment(0, "free"),
        2: budget_adjustment(40, "free"),
        3: budget_adjustment(500, "free"),
        4: 0.125,
        5: 0.125,
    }
    assert order_candidates(
        [1, 2, 3, 4, 5], scores, 5, score_adjustments=adjustments, supported_ids={5}
    ) == [3, 1, 2, 5]
    assert order_candidates(
        [1, 2, 3],
        scores,
        3,
        score_adjustments=adjustments,
        priorities={1: 0, 2: 0, 3: 2},
    ) == [1, 2, 3]
    # Raw model scores determine eligibility; affordability cannot rescue a low match.
    assert order_candidates([4], scores, 1, score_adjustments={4: 0.125}) == []
    # Keep the existing uncertain-candidate retrieval order.
    assert order_candidates(
        [2, 1], {1: (3, 0.1), 2: (3, 0.1)}, 2, score_adjustments=adjustments
    ) == [2, 1]
