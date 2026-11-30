"""Shared SQL eligibility rules for recommendation generation and reads."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.sql import ColumnElement, SQLColumnExpression

from ..models.calendar import CalendarEvent


def not_in_calendar(
    user_id: UUID, event_id: SQLColumnExpression[int] | int
) -> ColumnElement[bool]:
    """Exclude only this account's calendar memberships, not saved events."""
    return (
        ~select(CalendarEvent.event_id)
        .where(CalendarEvent.user_id == user_id, CalendarEvent.event_id == event_id)
        .exists()
    )
