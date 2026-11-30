import argparse
import logging
from contextlib import ExitStack
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from time import perf_counter
from uuid import UUID

from sqlalchemy import Select, delete, extract, func, literal, select, union_all
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, selectinload
from typesafe_sdk import TypeSafeClient

from ..db.database_sync import SessionLocal
from ..models.analytics import EventClicked, EventPopular, EventTrending
from ..models.availability import UserAvailability
from ..models.event import Event, Tag, Venue
from ..models.preferences import UserPreferences, UserPreferenceTag
from ..models.recommendation_refresh import RecommendationRefresh
from ..models.recommendations import UserRecommendedEvent
from ..models.rejections import EventRejection
from ..models.user_actions import EventSaved
from ..schemas.availability import AvailabilityWindow, WeeklyAvailability
from ..utils.availability import event_availability_priority
from ..utils.event_timing import recommendation_timing, toronto_now
from ..utils.recommendation_eligibility import not_in_calendar
from .batching import BATCH_SIZE, build_request, cache_contract, parse_answers
from .budget import budget_fit, budget_fit_expression
from .diagnostics import (
    MODEL,
    PROMPT_VERSION,
    new_report,
    record_response_usage,
    write_report,
)
from .evidence import build_evidence
from .occurrences import select_occurrences
from .payload import CONTENT_QUESTION, compact_event, compact_user
from .ranking import judgment_status, order_candidates
from .refresh import FAILURE_MESSAGE, Claim, aware
from .score_cache import fingerprint, load_scores, store_scores

logger = logging.getLogger(__name__)
HISTORY_LIMIT = 10
HISTORY_TIER_THRESHOLD = 10


class RecommendationScoringError(RuntimeError):
    """Jev could not complete a generation; existing results should be retained."""


def load_availability(session: Session, user_id: UUID) -> list[AvailabilityWindow]:
    """Read and normalise only this account's saved weekly availability."""
    rows = session.scalars(
        select(UserAvailability).where(UserAvailability.user_id == user_id)
    ).all()
    return WeeklyAvailability(
        windows=[
            AvailabilityWindow(
                day_of_week=row.day_of_week,
                start_minute=row.start_minute,
                end_minute=row.end_minute,
            )
            for row in rows
        ]
    ).windows


def update_trends(number: int = 50) -> None:
    """
    Update the 'event_trending' and 'event_popular' tables with a given <number> of events.

    Popularity is calculated by summing up all event saves, and clicks.
    So popularity_score = saves*2 + clicks.
    Trending is calculated by the same weighted score as popularity but with an added 'recency bias',
    a decay function with a half-life of 3 days.
    So trending_score = sum(save*0.5^(age/3))*2 + sum(click*0.5^(age/3))
    """
    HALF_LIFE_DAYS = 3

    print("Starting updates...")
    with SessionLocal() as session:
        # update popular
        interactions = union_all(
            select(EventSaved.event_id, EventSaved.timestamp, literal(2).label("w")),
            select(
                EventClicked.event_id,
                EventClicked.last_clicked.label("timestamp"),
                literal(1).label("w"),
            ),
        ).subquery("interactions")

        score = func.sum(interactions.c.w).label("score")
        last_interaction = func.max(interactions.c.timestamp).label("last_interaction")
        max_score = func.max(score).over()
        normalized_scores = func.coalesce(
            func.ln(1 + score) / func.nullif(func.ln(1 + max_score), 0),
            0.0,
        ).label("score")
        popularity_scores = (
            select(
                interactions.c.event_id,
                normalized_scores,
                func.now().label("updated_at"),
            )
            .group_by(interactions.c.event_id)
            .order_by(score.desc(), last_interaction.desc(), interactions.c.event_id)
            .limit(number)
        )

        stmt = insert(EventPopular).from_select(
            ["event_id", "score", "updated_at"], popularity_scores
        )
        session.execute(delete(EventPopular))
        session.execute(stmt)

        # update trending
        age_days = extract("epoch", func.now() - interactions.c.timestamp) / 86400.0
        decayed = interactions.c.w * func.power(0.5, age_days / HALF_LIFE_DAYS)
        score = func.sum(decayed).label("score")
        max_score = func.max(score).over()
        normalized_scores = func.coalesce(
            func.ln(1 + score) / func.nullif(func.ln(1 + max_score), 0),
            0.0,
        ).label("score")
        last_interaction = func.max(interactions.c.timestamp).label("last_interaction")
        trending_scores = (
            select(
                interactions.c.event_id,
                normalized_scores,
                func.now().label("updated_at"),
            )
            .group_by(interactions.c.event_id)
            .having(score > 0.1)
            .order_by(score.desc(), last_interaction.desc(), interactions.c.event_id)
            .limit(number)
        )

        stmt = insert(EventTrending).from_select(
            ["event_id", "score", "updated_at"], trending_scores
        )

        session.execute(delete(EventTrending))
        session.execute(stmt)
        session.commit()
    print("Updates done!")


def get_event_scores(user_id: str | UUID, number: int | None = None) -> Select:
    """Build per-event save/click scores for one account."""
    user_id = UUID(str(user_id))
    interactions = union_all(
        select(
            EventSaved.event_id,
            EventSaved.timestamp,
            literal(2).label("w"),
        ).where(EventSaved.user_id == user_id),
        select(
            EventClicked.event_id,
            EventClicked.last_clicked.label("timestamp"),
            literal(1).label("w"),
        ).where(EventClicked.user_id == user_id),
    ).subquery("interactions")

    event_scores = (
        select(interactions.c.event_id, func.sum(interactions.c.w).label("score"))
        .group_by(interactions.c.event_id)
        .order_by(func.sum(interactions.c.w).label("score").desc())
    )
    if number is not None:
        event_scores = event_scores.limit(number)
    return event_scores


def get_history_action_count(user_id: str | UUID) -> Select:
    """Count logged clicks plus current saves without multiplying joined rows."""
    user_id = UUID(str(user_id))
    clicks = (
        select(func.coalesce(func.sum(EventClicked.num_clicks), 0))
        .where(EventClicked.user_id == user_id)
        .scalar_subquery()
    )
    saves = (
        select(func.count())
        .select_from(EventSaved)
        .where(EventSaved.user_id == user_id)
        .scalar_subquery()
    )
    return select((clicks + saves).label("history_actions"))


def get_tag_scores(user_id: str | UUID, number: int | None = None) -> Select:
    """
    Get <number> of top tags from <user_id>, with scores.
    Return a SQL query that retrieves those tag scores.
    """
    user_id = UUID(str(user_id))
    event_scores = get_event_scores(user_id).subquery("event_scores")
    # Explicit onboarding interests seed scoring before a user has any history.
    signals = union_all(
        select(Tag.id.label("id"), event_scores.c.score.label("score"))
        .select_from(Event)
        .join(Event.tags)
        .join(event_scores, event_scores.c.event_id == Event.id),
        select(UserPreferenceTag.tag_id.label("id"), literal(2).label("score")).where(
            UserPreferenceTag.user_id == user_id
        ),
    ).subquery("tag_signals")
    tag_scores = (
        select(signals.c.id, func.sum(signals.c.score).label("score"))
        .group_by(signals.c.id)
        .subquery("tag_scores")
    )
    max_score = func.max(tag_scores.c.score).over()
    normalized_scores = func.coalesce(
        func.ln(1 + tag_scores.c.score) / func.nullif(func.ln(1 + max_score), 0), 0.0
    )
    result = select(tag_scores.c.id, normalized_scores.label("score")).order_by(
        normalized_scores.desc(), tag_scores.c.id
    )

    if number is not None:
        result = result.limit(number)
    return result


def retrieve(
    user_id: str | UUID,
    number: int = 50,
    location=None,
    *,
    diagnostics: dict | None = None,
) -> list[dict]:
    """
    Retrieve up to <number> distinct series representatives for one account.
    Return IDs and retrieval scores, preferring saved weekly availability.
    """
    user_id = UUID(str(user_id))
    INTERVAL = 30  # filter events by this number of days in the future
    current = toronto_now()
    DISTANCE = 10  # filter events by km away from user, if location is not None
    HALF_LIFE_DAYS = 7
    # LOW_DATA: weights when we don't know lots about the user - prioritise current trends
    WEIGHTS_LOW_DATA = {
        "trending": 0.3,
        "recency": 0.3,
        "tag": 0.3,
        "popularity": 0,
        "price": 0.1,
    }
    WEIGHTS = {
        "tag": 0.4,
        "recency": 0.2,
        "trending": 0.1,
        "popularity": 0.1,
        "price": 0.1,
    }
    filtered_events = (
        select(Event.id)
        .where(
            not_in_calendar(user_id, Event.id),
            Event.enddate >= current.date(),
            Event.startdate < current.date() + timedelta(days=INTERVAL),
        )
        .where(
            ~select(UserRecommendedEvent.event_id)
            .where(
                UserRecommendedEvent.user_id == user_id,
                UserRecommendedEvent.event_id == Event.id,
                UserRecommendedEvent.rejected.is_(True),
            )
            .exists()
        )
        .where(
            ~select(EventRejection.event_id)
            .where(
                EventRejection.user_id == user_id, EventRejection.event_id == Event.id
            )
            .exists()
        )
    )
    if location:
        filtered_events = filtered_events.join(Event.venue_obj).where(
            func.ST_DWithin(
                Venue.coordinates,
                func.ST_SetSRID(
                    func.ST_MakePoint(location.longitude, location.latitude),
                    4326,
                ),
                DISTANCE * 1000,  # 10 km, assuming geography
            )
        )
    filtered_events = filtered_events.subquery("filtered_events")
    with SessionLocal() as session:
        total_interactions = session.scalar(get_history_action_count(user_id))
        budget = session.scalar(
            select(UserPreferences.budget).where(UserPreferences.user_id == user_id)
        )

    normalized_tag_scores = get_tag_scores(user_id).subquery("normalized_tag_scores")
    event_tag_scores = (
        select(
            Event.id.label("event_id"),
            func.sum(normalized_tag_scores.c.score).label("score"),
        )
        .join(Event.tags)
        .join(
            normalized_tag_scores,
            normalized_tag_scores.c.id == Tag.id,
        )
        .group_by(Event.id)
        .subquery("event_tag_scores")
    )
    tag_score = func.coalesce(event_tag_scores.c.score, 0)
    popularity_score = func.coalesce(EventPopular.score, 0)
    trending_score = func.coalesce(EventTrending.score, 0)
    days_until = (
        func.extract(
            "epoch",
            Event.startdate - func.now(),
        )
        / 86400.0
    )
    recency_score = func.power(0.5, func.greatest(days_until, 0) / HALF_LIFE_DAYS)
    price_score = budget_fit_expression(Event.price, budget)

    established = total_interactions > HISTORY_TIER_THRESHOLD
    weights = WEIGHTS if established else WEIGHTS_LOW_DATA
    features = {
        "tag": tag_score,
        "popularity": popularity_score,
        "recency": recency_score,
        "trending": trending_score,
        "price": price_score,
    }
    total_score = sum(value * weights[name] for name, value in features.items()).label(
        "total_score"
    )
    query = (
        select(
            Event.id,
            Event.name,
            Event.description,
            Event.venue,
            Event.organizer,
            Event.startdate,
            Event.starttime,
            Event.enddate,
            Event.endtime,
            total_score.label("score"),
        )
        .join(
            filtered_events,
            filtered_events.c.id == Event.id,
        )
        .outerjoin(event_tag_scores, event_tag_scores.c.event_id == Event.id)
        .outerjoin(EventPopular, EventPopular.event_id == Event.id)
        .outerjoin(EventTrending, EventTrending.event_id == Event.id)
        .order_by(total_score.desc(), Event.id)
    )

    if diagnostics is not None:
        diagnostics["history_action_count"] = total_interactions
        diagnostics["history_tier_threshold"] = HISTORY_TIER_THRESHOLD
        diagnostics["history_tier"] = "established" if established else "low_data"
        diagnostics["retrieval_weights"] = weights.copy()
        query = query.add_columns(
            *(value.label(f"feature_{name}") for name, value in features.items())
        )

    with SessionLocal() as session:
        windows = load_availability(session, user_id)
        results = session.execute(query.execution_options(yield_per=500)).mappings()
        return select_occurrences(
            results, windows, number, diagnostics=diagnostics, now=current
        )


def load_user_details(user_id: str | UUID) -> dict:
    """Load readable onboarding interests and a bounded, correctly scoped history."""
    user_id = UUID(str(user_id))
    with SessionLocal() as session:
        selected_interests = session.scalars(
            select(Tag.name)
            .join(UserPreferenceTag, UserPreferenceTag.tag_id == Tag.id)
            .where(UserPreferenceTag.user_id == user_id)
            .order_by(Tag.name)
        ).all()
        tag_scores = get_tag_scores(user_id).subquery("user_tag_scores")
        top_tags = session.execute(
            select(Tag.name, tag_scores.c.score)
            .join(tag_scores, tag_scores.c.id == Tag.id)
            .order_by(tag_scores.c.score.desc(), Tag.id)
            .limit(HISTORY_LIMIT)
        ).all()
        event_scores = get_event_scores(user_id).subquery("user_event_scores")
        top_events = session.scalars(
            select(Event)
            .join(event_scores, event_scores.c.event_id == Event.id)
            .options(selectinload(Event.tags))
            .order_by(event_scores.c.score.desc(), Event.id)
            .limit(HISTORY_LIMIT)
        ).all()
        preferences = session.get(UserPreferences, user_id)
        return {
            "selected_interests": selected_interests,
            "top_tags": [
                {"name": name, "weight": round(float(score), 3)}
                for name, score in top_tags
            ],
            "top_events": [
                {
                    "name": event.name,
                    "tags": sorted(tag.name for tag in event.tags if tag.name),
                }
                for event in top_events
            ],
            "preferences": {
                "age_group": preferences.age_group if preferences else None,
                "budget": preferences.budget if preferences else None,
            },
            "availability": {
                "timezone": "America/Toronto",
                "windows": [
                    w.model_dump() for w in load_availability(session, user_id)
                ],
            },
        }


def rank(
    events: list[dict],
    user_id: str | UUID,
    number: int,
    *,
    diagnostics: dict | None = None,
    use_cache: bool = True,
    evidence: dict[int, dict] | None = None,
) -> list[dict]:
    """Rerank retrieval-ordered candidates, falling back for uncertain judgments.

    Confident low matches are omitted. Uncertain candidates retain their retrieval
    order behind confident matches. Transport/response failures abort this ranking
    so the caller can preserve the previous generation rather than store a partial one.
    """
    if number < 1:
        raise ValueError("number must be positive")
    if not events:
        return []
    user_details = load_user_details(user_id)
    windows = WeeklyAvailability.model_validate(
        {"windows": user_details["availability"]["windows"]}
    ).windows
    priorities = {}
    for event in events:
        priorities[event["id"]] = event_availability_priority(
            date.fromisoformat(event["startdate"]) if event.get("startdate") else None,
            time.fromisoformat(event["starttime"]) if event.get("starttime") else None,
            date.fromisoformat(event["enddate"]) if event.get("enddate") else None,
            time.fromisoformat(event["endtime"]) if event.get("endtime") else None,
            windows,
            ongoing=event.get("recommendation_status") == "ongoing",
        )
    budget = user_details["preferences"].get("budget")
    local_evidence = {
        event["id"]: build_evidence(
            event,
            user_details,
            "no_preference"
            if not windows
            else ("fits", "unknown", "conflicts")[priorities[event["id"]]],
        )
        for event in events
    }
    if evidence is not None:
        evidence.update(local_evidence)
    adjustments = {
        event_id: item["budget"]["score_adjustment"]
        for event_id, item in local_evidence.items()
    }
    semantic_user = compact_user(user_details)
    states = {
        event["id"]: {"user": semantic_user, "event": compact_event(event)}
        for event in events
    }
    keys = {
        event_id: fingerprint(
            state, cache_contract(CONTENT_QUESTION, BATCH_SIZE), MODEL, PROMPT_VERSION
        )
        for event_id, state in states.items()
    }
    judgments = {}
    records = (
        {row["event_id"]: row for row in diagnostics["candidates"]}
        if diagnostics is not None
        else {}
    )
    selected_interests = set(user_details["selected_interests"])
    history_tags = {tag["name"] for tag in user_details["top_tags"]}
    support = {
        event_id: item["matched_interests"]
        for event_id, item in local_evidence.items()
        if item["availability"] == "fits" and item["matched_interests"]
    }
    if diagnostics is not None:
        for event in events:
            record = records.get(event["id"])
            if record is not None:
                item = local_evidence[event["id"]]
                record["availability"] = item["availability"]
                record["interest_matches"] = sorted(
                    set(event.get("tags", [])) & selected_interests
                )
                record["signal_tag_matches"] = sorted(
                    set(event.get("tags", [])) & history_tags
                )
                record["borderline_supporting_tags"] = support.get(event["id"], [])
                record["confirmed_schedule_fit"] = item["availability"] == "fits"
                record["budget_fit"] = budget_fit(event.get("price"), budget)
                record["budget_status"] = item["budget"]["status"]
                record["budget_adjustment"] = adjustments[event["id"]]
                record["decision"] = "pending_scoring"

    def remember(event_id: int, score: float, confidence: float, source: str) -> None:
        path = judgment_status(score, confidence, supported=event_id in support)
        judgments[event_id] = (score, confidence)
        if event_id in records:
            records[event_id].update(
                jev_score=score,
                jev_confidence=confidence,
                ranking_path=path,
                budget_adjusted_score=score + adjustments[event_id],
                score_source=source,
            )

    started = perf_counter()
    batch_record = None
    try:
        cached = (
            load_scores(SessionLocal, UUID(str(user_id)), keys) if use_cache else {}
        )
        if diagnostics is not None:
            diagnostics["batch_size"] = BATCH_SIZE
            diagnostics["cache"].update(
                enabled=use_cache, hits=len(cached), misses=len(events) - len(cached)
            )
        fresh = {}
        for event_id, (score, confidence) in cached.items():
            remember(event_id, score, confidence, "cache")
        missing = [event for event in events if event["id"] not in cached]
        with ExitStack() as stack:
            client = stack.enter_context(TypeSafeClient()) if missing else None
            for offset in range(0, len(missing), BATCH_SIZE):
                batch = missing[offset : offset + BATCH_SIZE]
                state, questions, targets = build_request(
                    semantic_user, batch, CONTENT_QUESTION
                )
                if diagnostics is not None:
                    batch_record = {
                        "batch_id": len(diagnostics["batches"]) + 1,
                        "event_ids": [event["id"] for event in batch],
                        "status": "requesting",
                        "usage": None,
                    }
                    diagnostics["batches"].append(batch_record)
                    for event in batch:
                        if event["id"] in records:
                            records[event["id"]]["batch_id"] = batch_record["batch_id"]
                    diagnostics["requests_attempted"] += 1
                    diagnostics["usage"]["complete"] = False
                response = client.system_one(
                    model=MODEL, state=state, questions=questions
                )
                if diagnostics is not None:
                    batch_record["usage"] = record_response_usage(diagnostics, response)
                values = parse_answers(response, targets)
                fresh.update(values)
                for event_id, (score, confidence) in values.items():
                    remember(event_id, score, confidence, "jev")
                if diagnostics is not None:
                    batch_record["status"] = "validated"
            ordered = order_candidates(
                [event["id"] for event in events],
                judgments,
                number,
                priorities=priorities,
                supported_ids=set(support),
                score_adjustments=adjustments,
            )
        if use_cache:
            store_scores(SessionLocal, UUID(str(user_id)), keys, fresh)
        if diagnostics is not None and diagnostics["requests_attempted"] == 0:
            diagnostics["usage"].update(input_tokens=0, output_tokens=0, complete=True)
        if diagnostics is not None:
            positions = {
                event_id: position for position, event_id in enumerate(ordered, start=1)
            }
            for event_id, record in records.items():
                if event_id in judgments:
                    record["decision"] = (
                        record["ranking_path"]
                        if event_id in positions
                        or record["ranking_path"] == "confident_low_match"
                        else "rank_limit"
                    )
                    record["proposed_rank"] = positions.get(event_id)
            diagnostics["scoring_status"] = "completed"
    except Exception as exc:
        if diagnostics is not None:
            if batch_record is not None and batch_record["status"] == "requesting":
                batch_record.update(status="failed", error_type=type(exc).__name__)
            diagnostics.update(
                scoring_status="failed", scoring_error_type=type(exc).__name__
            )
            for event in events:
                record = records.get(event["id"])
                if record is not None:
                    record["decision"] = (
                        "scoring_run_failed"
                        if event["id"] in judgments
                        else "not_scored_after_failure"
                    )
        # Upstream exceptions can include payloads; log only their class.
        logger.warning("Recommendation scoring failed (%s)", type(exc).__name__)
        raise RecommendationScoringError(
            "Unable to complete recommendation scoring"
        ) from exc
    finally:
        if diagnostics is not None:
            diagnostics["scoring_elapsed_ms"] = round(
                (perf_counter() - started) * 1000, 2
            )

    if evidence is not None:
        for event_id, (score, confidence) in judgments.items():
            evidence[event_id].update(
                content={"score": score, "confidence": confidence},
                ranking_path=judgment_status(
                    score, confidence, supported=event_id in support
                ),
            )
    return [{"id": event_id} for event_id in ordered]


def insert_recommendations_for_user(
    user_id: str | UUID,
    num_retrieved: int = 50,
    num_ranked: int = 10,
    *,
    diagnostics: dict | None = None,
    refresh_claim: Claim | None = None,
    use_cache: bool = True,
) -> None:
    """Generate for the supplied user and atomically persist recommendation order.

    Jev runs outside the write transaction. If it fails, retain existing results;
    a user without any active results receives retrieval-order fallback instead.
    Rejected rows survive refreshes and cannot be resurrected by an upsert.
    """
    if num_retrieved < 1 or num_ranked < 1:
        raise ValueError("Recommendation limits must be positive")
    user_id = UUID(str(user_id))
    options = {"diagnostics": diagnostics} if diagnostics is not None else {}
    event_scores = retrieve(user_id, number=num_retrieved, **options)
    if not event_scores:
        if diagnostics is not None:
            diagnostics["status"] = "preserved_no_candidates"
        return
    with SessionLocal() as session:
        rows = session.scalars(
            select(Event)
            .options(selectinload(Event.tags))
            .where(
                Event.id.in_([event["id"] for event in event_scores]),
                not_in_calendar(user_id, Event.id),
            )
        ).all()
        by_id = {event.id: event for event in rows}
        # An IN query does not preserve the retrieval ranking.
        events = []
        for candidate in event_scores:
            event = by_id.get(candidate["id"])
            if event is None:
                if diagnostics is not None:
                    for record in diagnostics["candidates"]:
                        if record["event_id"] == candidate["id"]:
                            record["decision"] = "missing_event_or_calendar_member"
                continue
            events.append(
                {
                    "id": event.id,
                    "name": event.name,
                    "description": event.description,
                    "startdate": event.startdate.isoformat(),
                    "enddate": event.enddate.isoformat(),
                    "starttime": event.starttime.isoformat()
                    if event.starttime is not None
                    else None,
                    "endtime": event.endtime.isoformat()
                    if event.endtime is not None
                    else None,
                    "price": str(event.price) if event.price is not None else None,
                    "eighteenplus": event.eighteenplus,
                    "tags": sorted(tag.name for tag in event.tags if tag.name),
                    "recommendation_status": recommendation_timing(event),
                }
            )
    evidence: dict[int, dict] = {}
    fallback_reason = "no_matches"
    try:
        rank_options = options if use_cache else {**options, "use_cache": False}
        ranked = rank(
            events, user_id, number=num_ranked, evidence=evidence, **rank_options
        )
    except RecommendationScoringError:
        with SessionLocal() as session:
            existing = session.scalar(
                select(UserRecommendedEvent.event_id)
                .where(
                    UserRecommendedEvent.user_id == user_id,
                    UserRecommendedEvent.rejected.is_(False),
                    not_in_calendar(user_id, UserRecommendedEvent.event_id),
                    ~select(EventRejection.event_id)
                    .where(
                        EventRejection.user_id == user_id,
                        EventRejection.event_id == UserRecommendedEvent.event_id,
                    )
                    .exists(),
                )
                .limit(1)
            )
        if existing is not None:
            if diagnostics is not None:
                diagnostics["status"] = "preserved_scoring_failure"
            return
        ranked = []
        fallback_reason = "scoring_failure"
        if diagnostics is not None:
            diagnostics["fallback_reason"] = "scoring_failure"
    if not ranked:
        # An empty model ranking should not leave a new account with no suggestions.
        # Retrieval already applies temporal eligibility, grouping, and schedule priority.
        ranked = [{"id": event["id"]} for event in events[:num_ranked]]
        for event in ranked:
            if event["id"] in evidence:
                evidence[event["id"]].update(
                    ranking_path=f"retrieval_fallback_{fallback_reason}",
                )
        if diagnostics is not None:
            reason = diagnostics.setdefault("fallback_reason", "no_matches")
            selected = {event["id"] for event in ranked}
            attempted = {event["id"] for event in events}
            for record in diagnostics["candidates"]:
                if record["event_id"] in attempted:
                    record["decision"] = (
                        f"retrieval_fallback_{reason}"
                        if record["event_id"] in selected
                        else "rank_limit"
                    )
    if not ranked:
        if diagnostics is not None:
            diagnostics["status"] = "preserved_no_available_events"
        return
    with SessionLocal() as session:
        if refresh_claim is not None:
            job = session.scalar(
                select(RecommendationRefresh)
                .where(RecommendationRefresh.user_id == user_id)
                .with_for_update()
            )
            if (
                job is None
                or job.requested_version != refresh_claim.version
                or job.claim_token != refresh_claim.token
                or job.lease_expires_at is None
                or aware(job.lease_expires_at) <= datetime.now(UTC)
            ):
                if diagnostics is not None:
                    diagnostics["status"] = "superseded"
                return
        session.execute(
            delete(UserRecommendedEvent).where(
                UserRecommendedEvent.user_id == user_id,
                UserRecommendedEvent.rejected.is_(False),
                UserRecommendedEvent.event_id.not_in([event["id"] for event in ranked]),
            )
        )
        for position, event in enumerate(ranked, start=1):
            not_rejected = (
                ~select(EventRejection.event_id)
                .where(
                    EventRejection.user_id == user_id,
                    EventRejection.event_id == event["id"],
                )
                .exists()
            )
            statement = insert(UserRecommendedEvent).from_select(
                ["user_id", "event_id", "rejected", "rank_position", "evidence"],
                select(
                    literal(user_id, type_=UserRecommendedEvent.user_id.type),
                    literal(event["id"]),
                    literal(False),
                    literal(position),
                    literal(
                        evidence.get(event["id"]),
                        type_=UserRecommendedEvent.evidence.type,
                    ),
                ).where(not_rejected & not_in_calendar(user_id, event["id"])),
            )
            session.execute(
                statement.on_conflict_do_update(
                    index_elements=[
                        UserRecommendedEvent.user_id,
                        UserRecommendedEvent.event_id,
                    ],
                    set_={
                        "rank_position": position,
                        "evidence": statement.excluded.evidence,
                    },
                    where=UserRecommendedEvent.rejected.is_(False)
                    & not_rejected
                    & not_in_calendar(user_id, event["id"]),
                )
            )
        if refresh_claim is not None:
            # Publish results and complete the queue version atomically, so a crash
            # between generation and worker cleanup cannot rescore a finished job.
            job.completed_version = refresh_claim.version
            job.completed_at = datetime.now(UTC)
            job.error = (
                FAILURE_MESSAGE
                if diagnostics is not None
                and diagnostics.get("fallback_reason") == "scoring_failure"
                else None
            )
            job.claimed_version = job.claim_token = job.lease_expires_at = None
        session.commit()
        if diagnostics is not None:
            diagnostics["status"] = "updated"
            final_order = session.scalars(
                select(UserRecommendedEvent.event_id)
                .where(
                    UserRecommendedEvent.user_id == user_id,
                    UserRecommendedEvent.rejected.is_(False),
                    not_in_calendar(user_id, UserRecommendedEvent.event_id),
                    ~select(EventRejection.event_id)
                    .where(
                        EventRejection.user_id == user_id,
                        EventRejection.event_id == UserRecommendedEvent.event_id,
                    )
                    .exists(),
                )
                .order_by(
                    UserRecommendedEvent.rank_position, UserRecommendedEvent.event_id
                )
            ).all()
            positions = {
                event_id: position
                for position, event_id in enumerate(final_order, start=1)
            }
            for record in diagnostics["candidates"]:
                record["final_rank"] = positions.get(record["event_id"])
                if record.get("proposed_rank") and record["final_rank"] is None:
                    record["decision"] = "not_persisted_rejection_calendar_or_removal"
            diagnostics.update(status="updated", final_order=list(final_order))


def main(argv: list[str] | None = None) -> None:
    """Run generation with optional local diagnostics from the same scoring requests."""
    parser = argparse.ArgumentParser(
        description="Generate and store event recommendations for one user."
    )
    parser.add_argument(
        "user_id", type=UUID, help="Account UUID to generate recommendations for"
    )
    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="Bypass score reuse for a paid model experiment (does not populate the cache)",
    )
    parser.add_argument(
        "--report",
        type=Path,
        help="Write a local JSON ranking report (no extra Jev requests)",
    )
    arguments = parser.parse_args(argv)
    report = new_report() if arguments.report else None
    if report is not None:
        write_report(
            arguments.report, report
        )  # Fail before paid calls if the destination cannot be written.
    try:
        options = {"diagnostics": report} if report is not None else {}
        if arguments.no_cache:
            options["use_cache"] = False
        insert_recommendations_for_user(arguments.user_id, **options)
    except Exception as exc:
        if report is not None:
            report.update(
                status="updated_report_incomplete"
                if report["status"] == "updated"
                else "failed",
                error_type=type(exc).__name__,
            )
        raise
    finally:
        if report is not None:
            write_report(arguments.report, report)
            print(f"Ranking report written to {arguments.report} ({report['status']}).")


if __name__ == "__main__":
    main()
