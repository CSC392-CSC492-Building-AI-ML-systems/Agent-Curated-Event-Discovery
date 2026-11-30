"""Recommendation eligibility for Toronto-local event dates and times."""

import re
from collections.abc import Mapping
from datetime import datetime, time
from typing import Any

from .availability import AVAILABILITY_TIMEZONE

ELIGIBLE_STATUSES = frozenset({"upcoming", "ongoing"})
PACKAGE = re.compile(r"\b(?:series package|season pass|subscription package)\b", re.I)
RECURRING = re.compile(
    r"\b(?:weekly|recurring|every\s+(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)|(?:runs?|held|takes place)\s+(?:on\s+)?(?:mondays|tuesdays|wednesdays|thursdays|fridays|saturdays|sundays))\b",
    re.I,
)
ONGOING = re.compile(
    r"\b(?:exhibition|exhibit|on view|on display|drop[ -]?in|open studio)\b", re.I
)


def toronto_now() -> datetime:
    """Return an aware timestamp for the shared recommendation clock."""
    return datetime.now(AVAILABILITY_TIMEZONE)


def recommendation_timing(event: Any, now: datetime | None = None) -> str:
    """Classify an ORM event or native date/time mapping, without assuming opening hours.

    Ongoing eligibility requires explicit exhibition/drop-in evidence and a known
    end date. Recurrence/container wording cannot establish an attendable occurrence.
    Unknown times on today's dated occurrence remain eligible, but not confirmed open.
    """
    current = now or toronto_now()
    if current.utcoffset() is None:
        raise ValueError("Recommendation clock must include a timezone")
    current = current.astimezone(AVAILABILITY_TIMEZONE)
    read = (
        event.get
        if isinstance(event, Mapping)
        else lambda key: getattr(event, key, None)
    )
    start_date, end_date = read("startdate"), read("enddate")
    start_time, end_time = read("starttime"), read("endtime")
    if start_date is None:
        return "missing_start"
    if end_date is not None and end_date < start_date:
        return "invalid_dates"
    if end_date is not None and start_time is not None and end_time is not None:
        if datetime.combine(
            end_date, end_time, AVAILABILITY_TIMEZONE
        ) <= datetime.combine(start_date, start_time, AVAILABILITY_TIMEZONE):
            return "invalid_dates"
    if end_date is not None:
        if end_date < current.date():
            return "finished"
        if (
            end_time is not None
            and datetime.combine(end_date, end_time, AVAILABILITY_TIMEZONE) <= current
        ):
            return "finished"
    name, description = read("name") or "", read("description") or ""
    if PACKAGE.search(name):
        return "series_package"
    start = datetime.combine(start_date, start_time or time.min, AVAILABILITY_TIMEZONE)
    if start_date > current.date() or (start_time is not None and start > current):
        return "upcoming"
    if start_date == current.date() and start_time is None:
        return "upcoming"
    text = f"{name}\n{description}"
    if end_date is not None and ONGOING.search(text) and not RECURRING.search(text):
        return "ongoing"
    return "started"
