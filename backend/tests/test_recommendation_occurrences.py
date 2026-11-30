"""Recurring selection and weekly fit policies need no database or paid requests."""

from datetime import date, datetime, time

import pytest
from api.recommendation.occurrences import select_occurrences, series_key
from api.schemas.availability import AvailabilityWindow
from api.utils.availability import event_availability_priority


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch):
    monkeypatch.setattr(
        "api.recommendation.occurrences.toronto_now",
        lambda: datetime.fromisoformat("2026-11-26T17:00:00-05:00"),
    )


def window(day=0, start=540, end=1080):
    return AvailabilityWindow(day_of_week=day, start_minute=start, end_minute=end)


@pytest.mark.parametrize(
    "ongoing,windows,expected",
    [
        (True, [], 0),
        (False, [], 0),
        (True, [window()], 1),
        (False, [window()], 0),
        (True, [window(start=1080, end=1200)], 1),
        (False, [window(start=1080, end=1200)], 2),
    ],
)
def test_ongoing_session_hours_are_unknown_only_when_a_schedule_exists(
    ongoing, windows, expected
):
    sunday = date(2026, 12, 6)
    assert (
        event_availability_priority(
            sunday, time(12), sunday, time(16), windows, ongoing=ongoing
        )
        == expected
    )


def occurrence(event_id=1, **changes):
    return {
        "id": event_id,
        "name": "Sunday Crafternoon",
        "description": "Weekly crafts.",
        "venue": 1,
        "organizer": 2,
        "startdate": date(2026, 12, 6),
        "enddate": date(2026, 12, 6),
        "starttime": time(12),
        "endtime": time(16, 30),
        "score": 1.0,
        **changes,
    }


def test_nearest_fitting_occurrence_wins_over_higher_scoring_later_date():
    events = [
        occurrence(
            2, startdate=date(2026, 12, 13), enddate=date(2026, 12, 13), score=9
        ),
        occurrence(),
    ]
    assert select_occurrences(events, [window()], 10) == [{"id": 1, "score": 1.0}]


def test_fitting_date_wins_over_nearer_conflict_or_unknown():
    events = [
        occurrence(1, startdate=date(2026, 12, 4), enddate=date(2026, 12, 4)),
        occurrence(
            2, startdate=date(2026, 12, 5), enddate=date(2026, 12, 5), starttime=None
        ),
        occurrence(3),
    ]
    assert select_occurrences(events, [window()], 10)[0]["id"] == 3


def test_group_before_limit_does_not_lose_other_series():
    events = [occurrence(i, score=100) for i in range(1, 56)]
    events.append(occurrence(56, name="Other event", score=1))
    assert [e["id"] for e in select_occurrences(iter(events), [], 2)] == [1, 56]


def test_groups_are_conservative_and_keep_occurrence_records_unchanged():
    original = occurrence()
    assert series_key(original) == series_key(
        occurrence(2, name="  SUNDAY   Crafternoon  ")
    )
    for changes in (
        {"venue": 3},
        {"organizer": 3},
        {"name": "Saturday Crafternoon"},
        {"venue": None},
    ):
        assert series_key(original) != series_key(occurrence(2, **changes))
    assert series_key(occurrence(organizer=None)) != series_key(
        occurrence(2, organizer=None, description="Different class")
    )
    assert series_key(occurrence(name="C++")) != series_key(occurrence(2, name="C#"))
    select_occurrences([original], [window()], 1)
    assert "priority" not in original


@pytest.mark.parametrize(
    "changes,expected",
    [
        ({}, 0),
        ({"starttime": None}, 1),
        ({"endtime": None}, 1),
        ({"starttime": time(18), "endtime": None}, 2),
        ({"starttime": time(8)}, 2),
        ({"endtime": time(19)}, 2),
        ({"endtime": time(12)}, 1),
        ({"starttime": time(9), "endtime": time(18)}, 0),
        ({"starttime": time(17, 59, 59), "endtime": time(18, 0, 1)}, 2),
    ],
)
def test_whole_interval_unknown_time_and_exclusive_boundaries(changes, expected):
    e = occurrence(**changes)
    assert (
        event_availability_priority(
            e["startdate"], e["starttime"], e["enddate"], e["endtime"], [window()]
        )
        == expected
    )


def test_overnight_saturday_sunday_and_adjacent_windows():
    start, end = date(2026, 12, 5), date(2026, 12, 6)
    windows = [window(6, 1380, 1440), window(0, 0, 30), window(0, 30, 60)]
    assert event_availability_priority(start, time(23), end, time(1), windows) == 0
    assert event_availability_priority(start, time(23), end, time(1, 1), windows) == 2
    assert event_availability_priority(start, time(23), end, time.min, windows) == 0


def test_separate_windows_do_not_cover_a_gap_and_empty_means_unrestricted():
    sunday = date(2026, 12, 6)
    windows = [window(0, 540, 720), window(0, 900, 1080)]
    assert event_availability_priority(sunday, time(10), sunday, time(16), windows) == 2
    assert event_availability_priority(sunday, time(10), sunday, time(16), []) == 0


def test_unknown_times_rank_between_fits_and_conflicts():
    events = [
        occurrence(1, name="Conflict", starttime=time(8), score=100),
        occurrence(2, name="Unknown", starttime=None, score=50),
        occurrence(3, name="Fit", score=1),
    ]
    assert [e["id"] for e in select_occurrences(events, [window()], 3)] == [3, 2, 1]


def test_opt_in_evidence_contains_contributions_and_group_selection_without_descriptions():
    diagnostics = {"retrieval_weights": {"tag": 0.3, "price": 0.1}}
    events = [
        occurrence(1, feature_tag=2, feature_price=1, score=0.7),
        occurrence(2, feature_tag=2, feature_price=1, score=0.7),
    ]
    select_occurrences(events, [window()], 1, diagnostics=diagnostics)
    first, second = diagnostics["candidates"]
    assert first["features"] == {"tag": 2, "price": 1}
    assert first["contributions"] == {"tag": 0.6, "price": 0.1}
    assert first["decision"] == "pending_scoring"
    assert second["decision"] == "other_occurrence"
    assert second["selected_occurrence_id"] == 1
    assert "description" not in first
