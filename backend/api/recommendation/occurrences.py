"""Conservative recurring-series grouping without deleting individual occurrences."""

import unicodedata
from collections.abc import Iterable
from datetime import date, datetime, time

from ..schemas.availability import AvailabilityWindow
from ..utils.availability import event_availability_priority
from ..utils.event_timing import ELIGIBLE_STATUSES, recommendation_timing, toronto_now


def series_key(event: dict) -> tuple:
    """Match exact normalised title + venue + organiser; require description if no organiser.

    Unknown identity stays separate. Punctuation is retained so distinct names
    such as C++ and C# never collapse. This heuristic is not a persisted series ID.
    """

    def normalise(value: str | None) -> str:
        return " ".join(unicodedata.normalize("NFKC", value or "").casefold().split())

    title = normalise(event.get("name"))
    venue, organiser = event.get("venue"), event.get("organizer")
    description = normalise(event.get("description"))
    if not title or venue is None or (organiser is None and not description):
        return ("event", event["id"])
    return ("series", title, venue, organiser, description if organiser is None else "")


def select_occurrences(
    events: Iterable[dict],
    windows: list[AvailabilityWindow],
    limit: int | None,
    *,
    diagnostics: dict | None = None,
    now: datetime | None = None,
) -> list[dict]:
    """Select the nearest best-fitting date per series, then rank groups by fit/score.

    Consume the full eligible stream before applying the limit, so many dates of
    one series cannot crowd other series out of the candidate pool.
    """
    groups: dict[tuple, tuple[tuple, dict]] = {}
    evidence = []
    current = now or toronto_now()
    for event in events:
        temporal_status = recommendation_timing(event, current)
        priority = event_availability_priority(
            event["startdate"],
            event["starttime"],
            event["enddate"],
            event["endtime"],
            windows,
            ongoing=temporal_status == "ongoing",
        )
        choice = (
            priority,
            event["startdate"] or date.max,
            event["starttime"] or time.max,
            event["id"],
        )
        key = series_key(event)
        if diagnostics is not None:
            evidence.append(
                (
                    key,
                    {
                        "event_id": event["id"],
                        "name": event["name"],
                        "startdate": event["startdate"].isoformat()
                        if event["startdate"]
                        else None,
                        "starttime": event["starttime"].isoformat()
                        if event["starttime"]
                        else None,
                        "enddate": event["enddate"].isoformat()
                        if event["enddate"]
                        else None,
                        "endtime": event["endtime"].isoformat()
                        if event["endtime"]
                        else None,
                        "temporal_status": temporal_status,
                        "retrieval_score": float(event["score"]),
                        "features": {
                            name: float(event[f"feature_{name}"])
                            if event.get(f"feature_{name}") is not None
                            else None
                            for name in diagnostics.get("retrieval_weights", {})
                        },
                        "availability": "no_preference"
                        if not windows
                        else ("fits", "unknown", "conflicts")[priority],
                        "jev_score": None,
                        "jev_confidence": None,
                        "ranking_path": "not_scored",
                        "final_rank": None,
                    },
                )
            )
        if temporal_status in ELIGIBLE_STATUSES and (
            key not in groups or choice < groups[key][0]
        ):
            groups[key] = (choice, event)
    ordered = sorted(
        groups.values(),
        key=lambda entry: (entry[0][0], -float(entry[1]["score"]), entry[1]["id"]),
    )
    if diagnostics is not None:
        selected = {event["id"] for _, event in ordered[:limit]}
        for key, record in evidence:
            record["contributions"] = {
                name: value * diagnostics["retrieval_weights"][name]
                if value is not None
                else None
                for name, value in record["features"].items()
            }
            if record["temporal_status"] not in ELIGIBLE_STATUSES:
                record["selected_occurrence_id"] = None
                record["decision"] = record["temporal_status"]
                continue
            record["selected_occurrence_id"] = groups[key][1]["id"]
            representative = record["event_id"] == record["selected_occurrence_id"]
            record["decision"] = (
                "pending_scoring"
                if record["event_id"] in selected
                else "candidate_limit"
                if representative
                else "other_occurrence"
            )
        diagnostics["candidates"] = [record for _, record in evidence]
    return [
        {"id": event["id"], "score": event["score"]} for _, event in ordered[:limit]
    ]
