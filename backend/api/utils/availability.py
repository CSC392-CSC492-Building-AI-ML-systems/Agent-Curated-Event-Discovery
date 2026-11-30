from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from ..schemas.availability import AvailabilityWindow, WeeklyAvailability

AVAILABILITY_TIMEZONE = ZoneInfo("America/Toronto")


def availability_day_of_week(value: date | datetime) -> int:
    """Sunday = 0. Aware datetimes are converted to Toronto before taking the date.

    Naive datetimes and dates must already represent Toronto local time, as the
    current event database's date/time columns do.
    """
    if isinstance(value, datetime) and value.utcoffset() is not None:
        value = value.astimezone(AVAILABILITY_TIMEZONE)
    return (value.weekday() + 1) % 7


def event_availability_priority(
    start_date: date | None,
    start_time: time | None,
    end_date: date | None,
    end_time: time | None,
    windows: list[AvailabilityWindow],
    *,
    ongoing: bool = False,
) -> int:
    """Prefer full Toronto-local fits (0), then unknown times (1), then conflicts (2).

    Empty availability imposes no preference. Ongoing activities have unknown
    session hours regardless of their overall date span. A missing/invalid end
    cannot prove a full fit, but a start outside every window is a known conflict. Explicit
    multi-day intervals must fit each day's ranges, including midnight boundaries.
    """
    if not windows:
        return 0
    # A long exhibition/drop-in date span does not establish its session hours.
    if ongoing:
        return 1
    if start_date is None or start_time is None:
        return 1
    windows = WeeklyAvailability(windows=windows).windows
    start = datetime.combine(start_date, start_time)
    day_windows = [
        w for w in windows if w.day_of_week == availability_day_of_week(start)
    ]
    minute = start.hour * 60 + start.minute + start.second / 60
    if not any(w.start_minute <= minute < w.end_minute for w in day_windows):
        return 2
    if end_date is None or end_time is None:
        return 1
    end = datetime.combine(end_date, end_time)
    if end <= start:
        return 1
    # One complete week covers every weekly constraint; avoid iterating long spans.
    stop = min(end, start + timedelta(days=8))
    cursor = start
    while cursor < stop:
        midnight = datetime.combine(cursor.date() + timedelta(days=1), time.min)
        segment_end = min(midnight, stop)
        segment_start_minute = (
            cursor - datetime.combine(cursor.date(), time.min)
        ).total_seconds() / 60
        segment_end_minute = (
            segment_end - datetime.combine(cursor.date(), time.min)
        ).total_seconds() / 60
        if not any(
            w.day_of_week == availability_day_of_week(cursor)
            and w.start_minute <= segment_start_minute
            and segment_end_minute <= w.end_minute
            for w in windows
        ):
            return 2
        cursor = segment_end
    return 0
