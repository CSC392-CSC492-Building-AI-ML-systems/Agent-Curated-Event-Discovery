"""Temporal eligibility uses explicit Toronto-local boundaries and activity evidence."""

from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo

import pytest
from api.recommendation.occurrences import select_occurrences
from api.schemas.availability import AvailabilityWindow
from api.utils.event_timing import recommendation_timing

NOW = datetime(2026, 11, 26, 17, tzinfo=ZoneInfo("America/Toronto"))


def event(**changes):
    return {
        "id": 1,
        "name": "Concert",
        "description": "Live music",
        "venue": 1,
        "organizer": 1,
        "startdate": date(2026, 11, 29),
        "enddate": date(2026, 11, 29),
        "starttime": time(12),
        "endtime": time(16),
        "score": 1,
        **changes,
    }


@pytest.mark.parametrize(
    "changes,status",
    [
        ({}, "upcoming"),
        ({"startdate": date(2026, 11, 25), "enddate": date(2026, 11, 25)}, "finished"),
        (
            {"startdate": NOW.date(), "enddate": NOW.date(), "endtime": time(17)},
            "finished",
        ),
        (
            {"startdate": NOW.date(), "enddate": NOW.date(), "endtime": time(20)},
            "started",
        ),
        (
            {
                "startdate": NOW.date(),
                "enddate": NOW.date(),
                "starttime": time(18),
                "endtime": time(20),
            },
            "upcoming",
        ),
        (
            {
                "startdate": NOW.date(),
                "enddate": NOW.date(),
                "starttime": None,
                "endtime": None,
            },
            "upcoming",
        ),
        (
            {
                "name": "Art exhibition",
                "startdate": date(2026, 10, 24),
                "enddate": date(2026, 12, 20),
                "starttime": None,
                "endtime": None,
            },
            "ongoing",
        ),
        (
            {
                "name": "Drop-in crafts",
                "startdate": NOW.date(),
                "enddate": NOW.date(),
                "endtime": time(18),
            },
            "ongoing",
        ),
        (
            {
                "name": "Sunday Crafternoon",
                "description": "Drop-in sessions run on Sundays.",
                "startdate": date(2026, 10, 24),
                "enddate": date(2026, 12, 20),
            },
            "started",
        ),
        (
            {
                "name": "Hugh's Classical Series Package",
                "startdate": date(2026, 10, 18),
                "enddate": date(2026, 12, 20),
            },
            "series_package",
        ),
        ({"name": "Classical Series Package"}, "series_package"),
        (
            {
                "name": "Unknown long activity",
                "startdate": date(2026, 10, 24),
                "enddate": date(2026, 12, 20),
            },
            "started",
        ),
        (
            {
                "name": "Art exhibition",
                "startdate": date(2026, 10, 24),
                "enddate": None,
            },
            "started",
        ),
        ({"startdate": None}, "missing_start"),
        ({"enddate": date(2026, 11, 28)}, "invalid_dates"),
        ({"endtime": time(11)}, "invalid_dates"),
    ],
)
def test_eligibility(changes, status):
    assert recommendation_timing(event(**changes), NOW) == status


def test_toronto_clock_and_date_only_end_are_not_utc_midnight():
    value = event(
        name="Art exhibition",
        startdate=date(2026, 10, 24),
        enddate=NOW.date(),
        starttime=None,
        endtime=None,
    )
    assert (
        recommendation_timing(value, datetime(2026, 11, 27, 4, 59, tzinfo=timezone.utc))
        == "ongoing"
    )
    assert (
        recommendation_timing(value, datetime(2026, 11, 27, 5, tzinfo=timezone.utc))
        == "finished"
    )
    with pytest.raises(ValueError):
        recommendation_timing(value, datetime(2026, 11, 26, 17))


def test_started_series_is_skipped_and_next_occurrence_is_used():
    values = [
        event(
            startdate=date(2026, 11, 22),
            enddate=date(2026, 12, 20),
            description="Weekly music",
        ),
        event(id=2, startdate=date(2026, 11, 29), enddate=date(2026, 11, 29)),
    ]
    assert select_occurrences(values, [], 10, now=NOW) == [{"id": 2, "score": 1}]


def test_ongoing_hours_unknown_and_diagnostics_include_end_fields():
    value = event(
        name="Art exhibition",
        startdate=date(2026, 10, 24),
        enddate=date(2026, 12, 20),
        starttime=None,
        endtime=None,
    )
    diagnostics = {"retrieval_weights": {}}
    windows = [AvailabilityWindow(day_of_week=0, start_minute=540, end_minute=1080)]
    assert select_occurrences([value], windows, 10, diagnostics=diagnostics, now=NOW)
    record = diagnostics["candidates"][0]
    assert record["temporal_status"] == "ongoing"
    assert record["availability"] == "unknown"
    assert record["enddate"] == "2026-12-20"
    assert record["endtime"] is None
