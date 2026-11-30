"""Local affordability policy; budget is a preference, never a price floor."""

import math
from decimal import Decimal

from sqlalchemy import String, case, cast, literal, or_
from sqlalchemy.sql import ColumnElement, SQLColumnExpression

BUDGET_CAPS = {
    "free": 0.0,
    "under_25": 25.0,
    "25_to_50": 50.0,
    "50_to_100": 100.0,
    "100_to_200": 200.0,
    "over_200": None,
}
# Provisional maximum spread of 0.25 points on the model's 0–4 rating scale.
# It changes order within a judgment/schedule tier, never eligibility thresholds.
BUDGET_ADJUSTMENT_WEIGHT = 0.25


def affordability(
    price: Decimal | float | None,
    maximum: float | None,
    *,
    unbounded: bool = False,
) -> float:
    """Shared 0–1 fit for a typical spending ceiling, including offline fixtures."""
    if price is None or (maximum is None and not unbounded):
        return 0.5
    amount = float(price)
    if not math.isfinite(amount) or amount < 0:
        return 0.5
    if unbounded or amount <= maximum:
        return 1.0
    return maximum / amount if maximum else 0.0


def budget_fit(price: Decimal | float | None, budget: str | None) -> float:
    """Missing/invalid prices or preferences are neutral; lower prices still fit."""
    return affordability(price, BUDGET_CAPS.get(budget), unbounded=budget == "over_200")


def budget_adjustment(price: Decimal | float | None, budget: str | None) -> float:
    """Bound the final adjustment to ±0.125; no preference means no adjustment."""
    return BUDGET_ADJUSTMENT_WEIGHT * (budget_fit(price, budget) - 0.5)


def budget_status(price: Decimal | float | None, budget: str | None) -> str:
    if budget not in BUDGET_CAPS:
        return "no_preference"
    if price is None:
        return "unknown_price"
    if not math.isfinite(float(price)) or float(price) < 0:
        return "invalid_price"
    return "within_budget" if budget_fit(price, budget) == 1 else "above_budget"


def budget_fit_expression(
    price: SQLColumnExpression, budget: str | None
) -> ColumnElement:
    """SQL equivalent of budget_fit for candidate retrieval before its limit."""
    if budget not in BUDGET_CAPS:
        return literal(0.5)
    invalid = or_(
        price.is_(None),
        price < 0,
        cast(price, String).in_(["NaN", "Infinity", "-Infinity", "Inf", "-Inf"]),
    )
    cap = BUDGET_CAPS[budget]
    if cap is None:
        return case((invalid, 0.5), else_=1.0)
    if cap == 0:
        return case((invalid, 0.5), (price == 0, 1.0), else_=0.0)
    return case((invalid, 0.5), (price <= cap, 1.0), else_=literal(cap) / price)
