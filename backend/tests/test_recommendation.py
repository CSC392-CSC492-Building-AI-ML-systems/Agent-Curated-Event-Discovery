"""Recommendation regressions use SQLite and mocked Jev, never live accounts/API calls."""

import asyncio
import json
import os
from datetime import UTC, date, datetime, time, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from sqlalchemy import Text, create_engine, event, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

with patch.dict(
    os.environ,
    {
        "DATABASE_URL_SYNC": "postgresql+psycopg2://test:test@localhost/test",
        "DATABASE_URL": "postgresql+asyncpg://test:test@localhost/test",
        "SUPABASE_URL": "https://test.invalid",
    },
):
    from api.models.availability import UserAvailability
    from api.models.calendar import CalendarEvent
    from api.models.event import Base, Event, Organizer, Tag, Venue, event_tags
    from api.models.preferences import UserPreferences, UserPreferenceTag
    from api.models.recommendations import UserRecommendedEvent
    from api.models.recommendation_refresh import RecommendationRefresh
    from api.models.recommendation_score import RecommendationScore
    from api.models.rejections import EventRejection
    from api.models.user_actions import EventSaved
    from api.recommendation import recommendation as rec
    from api.routers.users import get_recommended_events


@pytest.fixture
def database(monkeypatch):
    # Existing policy tests isolate single-event transport. Production-sized
    # batch integration tests below explicitly restore the default size of three.
    monkeypatch.setattr(rec, "BATCH_SIZE", 1)
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def configure(connection, _):
        for name in ("ST_AsBinary", "ST_AsGeoJSON", "ST_GeogFromText"):
            connection.create_function(name, 1, lambda value: value)
        connection.create_function("AsGeoJSON", -1, lambda value, *args: value)
        connection.create_function("AsBinary", -1, lambda value, *args: value)
        connection.create_function("pg_advisory_xact_lock", 1, lambda value: None)

    coordinates = Venue.__table__.c.coordinates
    original = coordinates.type
    coordinates.type = Text()
    try:
        Base.metadata.create_all(
            engine,
            tables=[
                Venue.__table__,
                Organizer.__table__,
                Event.__table__,
                Tag.__table__,
                event_tags,
                UserPreferences.__table__,
                UserPreferenceTag.__table__,
                EventSaved.__table__,
                CalendarEvent.__table__,
                RecommendationRefresh.__table__,
                RecommendationScore.__table__,
                UserRecommendedEvent.__table__,
                EventRejection.__table__,
                UserAvailability.__table__,
            ],
        )
    finally:
        coordinates.type = original
    # Auth FKs belong to Supabase; only interaction fields are needed here.
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE event_clicked (user_id CHAR(32), event_id INTEGER, "
            "num_clicks INTEGER, last_clicked DATETIME, PRIMARY KEY (user_id, event_id))"
        )
    monkeypatch.setattr(rec, "SessionLocal", lambda: Session(engine))
    monkeypatch.setattr(
        rec, "toronto_now", lambda: datetime.fromisoformat("2026-11-26T17:00:00-05:00")
    )
    monkeypatch.setattr("api.routers.users.toronto_now", rec.toronto_now)
    monkeypatch.setattr("api.recommendation.occurrences.toronto_now", rec.toronto_now)
    with Session(engine) as db:
        art, music = Tag(id=1, name="Art"), Tag(id=2, name="Music")
        venue = Venue(id=1, name="Gallery", address="Toronto")
        db.add_all([art, music, venue])
        for event_id in range(1, 16):
            db.add(
                Event(
                    id=event_id,
                    name=f"Event {event_id}",
                    description="An art workshop",
                    startdate=date(2026, 12, 1),
                    enddate=date(2026, 12, 1),
                    venue_obj=venue,
                    link="https://example.com",
                    eighteenplus=False,
                    price=10,
                    tags=[art],
                    saves=0,
                )
            )
        db.commit()
    yield engine
    engine.dispose()


def seed_preferences(engine, user_id, tag_id=1):
    with Session(engine) as db:
        db.add(
            UserPreferences(
                user_id=user_id, onboarding_completed=True, budget="under_25"
            )
        )
        db.add(UserPreferenceTag(user_id=user_id, tag_id=tag_id))
        db.commit()


def candidates(*ids):
    return [
        {"id": event_id, "name": f"Event {event_id}", "tags": ["Art"]}
        for event_id in ids
    ]


def jev(monkeypatch, answers):
    client = MagicMock()
    client.__enter__.return_value = client
    client.system_one.side_effect = [
        answer
        if isinstance(answer, Exception)
        else SimpleNamespace(
            answers={
                "event_attendance": SimpleNamespace(
                    score=answer[0], confidence=answer[1]
                )
            }
        )
        for answer in answers
    ]
    monkeypatch.setattr(rec, "TypeSafeClient", lambda: client)
    return client


def batched_jev(monkeypatch, mutate=None):
    """Exercise production batch size, answer routing and response-level usage."""
    monkeypatch.setattr(rec, "BATCH_SIZE", 3)
    client = MagicMock()
    client.__enter__.return_value = client

    def respond(**request):
        answers = {}
        for key in reversed(request["questions"]):
            event_id = (
                int(request["state"]["event"]["name"].split()[-1])
                if key == "event_attendance"
                else int(key[1:])
            )
            answers[key] = SimpleNamespace(score=2 + event_id / 10, confidence=0.9)
        if mutate is not None:
            mutate(answers, client.system_one.call_count)
        return SimpleNamespace(
            answers=answers,
            usage=SimpleNamespace(
                input_tokens=40 + len(answers) * 100, output_tokens=len(answers) * 20
            ),
        )

    client.system_one.side_effect = respond
    monkeypatch.setattr(rec, "TypeSafeClient", lambda: client)
    return client


def test_production_batches_route_unordered_answers_count_usage_once_and_cache_all(
    database, monkeypatch
):
    user = uuid4()
    client = batched_jev(monkeypatch)
    values = candidates(7, 1, 6, 2, 5, 3, 4)
    report = rec.new_report()
    report["candidates"] = [{"event_id": r["id"]} for r in values]
    result = rec.rank(values, user, 7, diagnostics=report)
    assert [r["id"] for r in result] == [7, 6, 5, 4, 3, 2, 1]
    assert client.system_one.call_count == 3
    assert [b["event_ids"] for b in report["batches"]] == [[7, 1, 6], [2, 5, 3], [4]]
    for request in client.system_one.call_args_list[:2]:
        state, questions = request.kwargs["state"], request.kwargs["questions"]
        assert set(state["events"]) == set(questions)
        assert all(
            f"events.{key}" in question.instructions
            for key, question in questions.items()
        )
    assert report["schema_version"] == 2
    assert report["batch_size"] == 3
    assert report["requests_attempted"] == report["responses_received"] == 3
    assert report["usage"] == {
        "input_tokens": 820,
        "output_tokens": 140,
        "input_tokens_responses": 3,
        "output_tokens_responses": 3,
        "complete": True,
    }
    assert all(b["status"] == "validated" for b in report["batches"])
    assert all("usage" not in r and "batch_id" in r for r in report["candidates"])
    with Session(database) as db:
        assert len(db.scalars(select(RecommendationScore)).all()) == 7
    forbidden = MagicMock(side_effect=AssertionError("All judgments are cached"))
    monkeypatch.setattr(rec, "TypeSafeClient", forbidden)
    second = rec.new_report()
    assert rec.rank(values, user, 7, diagnostics=second) == result
    forbidden.assert_not_called()
    assert second["cache"]["hits"] == 7
    assert second["batches"] == []
    assert second["requests_attempted"] == second["usage"]["input_tokens"] == 0


def test_production_batch_contains_only_cache_misses(database, monkeypatch):
    user = uuid4()
    batched_jev(monkeypatch)
    rec.rank(candidates(1, 3, 5), user, 3)
    client = batched_jev(monkeypatch)
    report = rec.new_report()
    rec.rank(candidates(5, 2, 1, 4, 3, 6), user, 6, diagnostics=report)
    assert client.system_one.call_count == 1
    assert set(client.system_one.call_args.kwargs["state"]["events"]) == {
        "e2",
        "e4",
        "e6",
    }
    assert report["cache"] == {"enabled": True, "hits": 3, "misses": 3}


def test_production_batch_cache_survives_local_budget_and_schedule_edits(
    database, monkeypatch
):
    user = uuid4()
    seed_preferences(database, user)
    details = rec.load_user_details(user)
    details["preferences"]["budget"] = "over_200"
    monkeypatch.setattr(rec, "load_user_details", lambda _: details)
    values = [
        {
            **candidates(1)[0],
            "price": 10,
            "startdate": "2026-12-02",
            "enddate": "2026-12-02",
            "starttime": "18:00:00",
            "endtime": "19:00:00",
        },
        {
            **candidates(2)[0],
            "price": 100,
            "startdate": "2026-12-07",
            "enddate": "2026-12-07",
            "starttime": "18:00:00",
            "endtime": "19:00:00",
        },
    ]
    client = batched_jev(monkeypatch)
    assert rec.rank(values, user, 2) == [{"id": 2}, {"id": 1}]
    assert client.system_one.call_count == 1
    forbidden = MagicMock(
        side_effect=AssertionError("Budget/schedule must not rescore content")
    )
    monkeypatch.setattr(rec, "TypeSafeClient", forbidden)
    details["preferences"]["budget"] = "under_25"
    assert rec.rank(values, user, 2) == [{"id": 1}, {"id": 2}]
    details["availability"]["windows"] = [
        {"day_of_week": 1, "start_minute": 1020, "end_minute": 1200}
    ]
    report = rec.new_report()
    assert rec.rank(values, user, 2, diagnostics=report) == [{"id": 2}, {"id": 1}]
    assert report["cache"]["hits"] == 2
    assert report["requests_attempted"] == 0
    forbidden.assert_not_called()


@pytest.mark.parametrize(
    "fault",
    ["missing", "extra", "wrong_ids", "nan_score", "bad_confidence", "transport"],
)
def test_invalid_or_failed_batch_preserves_generation_and_does_not_cache_partial_scores(
    database, monkeypatch, fault
):
    user = uuid4()
    with Session(database) as db:
        db.add(
            UserRecommendedEvent(
                user_id=user, event_id=9, rejected=False, rank_position=1
            )
        )
        db.commit()

    def corrupt(answers, call):
        if call != 2:
            return
        if fault == "missing":
            answers.pop("e5")
        elif fault == "extra":
            answers["e999"] = answers["e4"]
        elif fault == "wrong_ids":
            answers["event_attendance"] = answers.pop("e4")
        elif fault == "nan_score":
            answers["e5"].score = float("nan")
        elif fault == "bad_confidence":
            answers["e5"].confidence = 2
        else:
            raise RuntimeError("sensitive-service-response")

    client = batched_jev(monkeypatch, corrupt)
    monkeypatch.setattr(
        rec, "retrieve", lambda *args, **kwargs: candidates(1, 2, 3, 4, 5)
    )
    report = rec.new_report()
    report["candidates"] = [{"event_id": i} for i in range(1, 6)]
    rec.insert_recommendations_for_user(user, diagnostics=report)
    assert (
        client.system_one.call_count == 2
    )  # No automatic per-event retry/fallback calls.
    assert report["status"] == "preserved_scoring_failure"
    assert [b["status"] for b in report["batches"]] == ["validated", "failed"]
    assert "jev_score" not in report["candidates"][3]
    assert "jev_score" not in report["candidates"][4]
    assert "sensitive-service-response" not in json.dumps(report)
    with Session(database) as db:
        assert db.scalars(select(RecommendationScore)).all() == []
        assert db.scalars(
            select(UserRecommendedEvent.event_id).where(
                UserRecommendedEvent.user_id == user
            )
        ).all() == [9]


def test_first_generation_failed_batch_keeps_existing_retrieval_fallback(
    database, monkeypatch
):
    def missing(answers, _):
        answers.clear()

    client = batched_jev(monkeypatch, missing)
    user = uuid4()
    monkeypatch.setattr(rec, "retrieve", lambda *args, **kwargs: candidates(1, 2, 3))
    report = rec.new_report()
    rec.insert_recommendations_for_user(user, diagnostics=report)
    assert report["status"] == "updated"
    assert report["fallback_reason"] == "scoring_failure"
    assert report["final_order"] == [1, 2, 3]
    assert client.system_one.call_count == 1


def test_old_individual_cache_entry_is_not_reused_as_a_batched_judgment(
    database, monkeypatch
):
    user = uuid4()
    values = candidates(1)
    state = {
        "user": rec.compact_user(rec.load_user_details(user)),
        "event": rec.compact_event(values[0]),
    }
    old_key = rec.fingerprint(
        state, rec.CONTENT_QUESTION, rec.MODEL, rec.PROMPT_VERSION
    )
    with Session(database) as db:
        db.add(
            RecommendationScore(
                user_id=user,
                event_id=1,
                input_hash=old_key,
                score=4,
                confidence=1,
                created_at=datetime.now(UTC),
            )
        )
        db.commit()
    client = batched_jev(monkeypatch)
    report = rec.new_report()
    rec.rank(values, user, 1, diagnostics=report)
    assert client.system_one.call_count == 1
    assert report["cache"]["hits"] == 0


@pytest.mark.parametrize(
    "click_counts,saves,expected_count,expected_tier",
    [
        ([], 0, 0, "low_data"),
        ([10], 0, 10, "low_data"),
        ([11], 0, 11, "established"),
        ([], 10, 10, "low_data"),
        ([], 11, 11, "established"),
        ([5], 5, 10, "low_data"),
        ([6], 5, 11, "established"),
        ([2, 3], 5, 10, "low_data"),
    ],
)
def test_history_tier_counts_repeat_clicks_and_saves_with_account_isolation(
    database, monkeypatch, click_counts, saves, expected_count, expected_tier
):
    user, other = uuid4(), uuid4()
    with Session(database) as db:
        for event_id, clicks in enumerate(click_counts, start=1):
            db.execute(
                rec.EventClicked.__table__.insert().values(
                    user_id=user,
                    event_id=event_id,
                    num_clicks=clicks,
                    last_clicked=datetime(2026, 11, 1),
                )
            )
        db.add_all(EventSaved(user_id=user, event_id=i) for i in range(1, saves + 1))
        db.execute(
            rec.EventClicked.__table__.insert().values(
                user_id=other,
                event_id=1,
                num_clicks=1000,
                last_clicked=datetime(2026, 11, 1),
            )
        )
        db.add(EventSaved(user_id=other, event_id=1))
        db.commit()
        assert db.scalar(rec.get_history_action_count(user)) == expected_count
        assert db.scalar(rec.get_history_action_count(other)) == 1001

    class CandidateSession(Session):
        def execute(self, statement, *args, **kwargs):
            if statement.get_execution_options().get("yield_per"):
                return SimpleNamespace(mappings=lambda: iter([]))
            return super().execute(statement, *args, **kwargs)

    monkeypatch.setattr(rec, "SessionLocal", lambda: CandidateSession(database))
    report = rec.new_report()
    rec.retrieve(user, diagnostics=report)
    assert report["history_action_count"] == expected_count
    assert report["history_tier_threshold"] == 10
    assert report["history_tier"] == expected_tier
    assert report["retrieval_weights"] == (
        {"tag": 0.4, "recency": 0.2, "trending": 0.1, "popularity": 0.1, "price": 0.1}
        if expected_tier == "established"
        else {
            "tag": 0.3,
            "recency": 0.3,
            "trending": 0.3,
            "popularity": 0,
            "price": 0.1,
        }
    )


def test_history_count_tracks_repeat_counter_updates_and_current_saves(database):
    user = uuid4()
    with Session(database) as db:
        db.execute(
            rec.EventClicked.__table__.insert().values(
                user_id=user,
                event_id=1,
                num_clicks=2,
                last_clicked=datetime(2026, 11, 1),
            )
        )
        db.add(EventSaved(user_id=user, event_id=1))
        db.commit()
        assert db.scalar(rec.get_history_action_count(user)) == 3
        db.execute(
            rec.EventClicked.__table__.update()
            .where(
                rec.EventClicked.user_id == user,
                rec.EventClicked.event_id == 1,
            )
            .values(num_clicks=10)
        )
        db.commit()
        assert db.scalar(rec.get_history_action_count(user)) == 11
        db.delete(db.get(EventSaved, (user, 1)))
        db.commit()
        assert db.scalar(rec.get_history_action_count(user)) == 10


def test_onboarding_interests_seed_scores_without_history_and_stay_account_scoped(
    database,
):
    user, other = uuid4(), uuid4()
    seed_preferences(database, user)
    seed_preferences(database, other, tag_id=2)
    with Session(database) as db:
        assert db.execute(rec.get_tag_scores(user)).all() == [(1, 1.0)]
        assert db.execute(rec.get_tag_scores(other)).all() == [(2, 1.0)]
        assert db.execute(rec.get_tag_scores(uuid4())).all() == []


def test_history_contains_readable_events_and_tags_and_is_bounded(database):
    user = uuid4()
    seed_preferences(database, user)
    with Session(database) as db:
        db.add_all(
            EventSaved(user_id=user, event_id=i, timestamp=datetime(2026, 11, 1))
            for i in range(1, 16)
        )
        db.commit()
    details = rec.load_user_details(user)
    assert details["selected_interests"] == ["Art"]
    assert details["top_tags"] == [{"name": "Art", "weight": 1.0}]
    assert len(details["top_events"]) == rec.HISTORY_LIMIT
    assert details["top_events"][0] == {"name": "Event 1", "tags": ["Art"]}
    assert rec.load_user_details(uuid4()) == {
        "selected_interests": [],
        "top_tags": [],
        "top_events": [],
        "preferences": {"age_group": None, "budget": None},
        "availability": {"timezone": "America/Toronto", "windows": []},
    }


def test_save_and_click_weights_still_contribute_to_personal_scores(database):
    user = uuid4()
    with Session(database) as db:
        db.add(EventSaved(user_id=user, event_id=1, timestamp=datetime(2026, 11, 1)))
        db.execute(
            rec.EventClicked.__table__.insert().values(
                user_id=user,
                event_id=1,
                num_clicks=4,
                last_clicked=datetime(2026, 11, 2),
            )
        )
        db.commit()
        assert db.execute(rec.get_event_scores(user)).all() == [(1, 3)]


def test_rank_uses_readable_json_and_keeps_uncertain_candidates_in_retrieval_order(
    database, monkeypatch
):
    client = jev(monkeypatch, [(2, 0.1), (4, 0.9), (0, 0.9), (3, 0.2)])
    result = rec.rank(candidates(4, 2, 3, 1), uuid4(), number=4)
    assert result == [{"id": 2}, {"id": 4}, {"id": 1}]
    state = client.system_one.call_args_list[0].kwargs["state"]
    assert json.loads(json.dumps(state))["event"]["tags"] == ["Art"]


@pytest.mark.parametrize(
    "answer", [RuntimeError("offline"), (float("nan"), 0.9), (4, 2)]
)
def test_failed_or_malformed_scoring_never_returns_a_partial_generation(
    database, monkeypatch, answer
):
    jev(monkeypatch, [(4, 0.9), answer])
    with pytest.raises(rec.RecommendationScoringError):
        rec.rank(candidates(1, 2), uuid4(), number=2)


def test_confident_ties_preserve_retrieval_order(database, monkeypatch):
    jev(monkeypatch, [(3, 0.9), (3, 0.9)])
    assert rec.rank(candidates(9, 2), uuid4(), number=2) == [{"id": 9}, {"id": 2}]


def test_generation_uses_requested_user_preserves_rejections_and_serves_rank_order(
    database, monkeypatch
):
    user, other = uuid4(), uuid4()
    with Session(database) as db:
        db.add_all(
            [
                UserRecommendedEvent(user_id=user, event_id=1, rejected=True),
                UserRecommendedEvent(
                    user_id=user, event_id=2, rejected=False, rank_position=1
                ),
                UserRecommendedEvent(
                    user_id=other, event_id=3, rejected=False, rank_position=1
                ),
            ]
        )
        db.commit()
    monkeypatch.setattr(
        rec, "retrieve", lambda owner, number: [{"id": i} for i in (4, 1, 2)]
    )
    owners = []

    def ranked(events, owner, number, *, evidence):
        owners.append(owner)
        assert [event["id"] for event in events] == [4, 1, 2]
        assert events[0]["tags"] == ["Art"]
        json.dumps(events)
        return [{"id": 4}, {"id": 1}, {"id": 2}]

    monkeypatch.setattr(rec, "rank", ranked)
    rec.insert_recommendations_for_user(str(user))
    assert owners == [user]
    with Session(database) as db:
        assert db.get(UserRecommendedEvent, (user, 1)).rejected is True
        assert db.get(UserRecommendedEvent, (other, 3)).rank_position == 1

        class AsyncDB:
            async def execute(self, statement):
                return db.execute(statement)

        served = asyncio.run(
            get_recommended_events(user={"sub": str(user)}, db=AsyncDB())
        )
        assert [event["id"] for event in served] == [4, 2]


def test_scoring_failure_preserves_existing_recommendations(database, monkeypatch):
    user = uuid4()
    with Session(database) as db:
        db.add(
            UserRecommendedEvent(
                user_id=user, event_id=8, rejected=False, rank_position=1
            )
        )
        db.commit()
    monkeypatch.setattr(rec, "retrieve", lambda *args, **kwargs: [{"id": 2}, {"id": 1}])
    monkeypatch.setattr(
        rec, "rank", MagicMock(side_effect=rec.RecommendationScoringError())
    )
    rec.insert_recommendations_for_user(user)
    with Session(database) as db:
        assert db.scalars(select(UserRecommendedEvent.event_id)).all() == [8]


def test_first_generation_can_fall_back_without_jev(database, monkeypatch):
    user = uuid4()
    monkeypatch.setattr(rec, "retrieve", lambda *args, **kwargs: [{"id": 9}, {"id": 2}])
    monkeypatch.setattr(
        rec, "rank", MagicMock(side_effect=rec.RecommendationScoringError())
    )
    rec.insert_recommendations_for_user(user)
    with Session(database) as db:
        assert db.scalars(
            select(UserRecommendedEvent.event_id).order_by(
                UserRecommendedEvent.rank_position
            )
        ).all() == [9, 2]


def test_empty_jev_matches_populate_from_retrieval_and_record_exploration(
    database, monkeypatch
):
    user, other = uuid4(), uuid4()
    with Session(database) as db:
        db.add(UserRecommendedEvent(user_id=user, event_id=1, rejected=True))
        db.add(
            UserRecommendedEvent(
                user_id=other, event_id=3, rejected=False, rank_position=1
            )
        )
        db.commit()

    def retrieve(owner, number, *, diagnostics):
        diagnostics["candidates"] = [
            dict(event_id=i, final_rank=None) for i in (9, 2, 4)
        ]
        return [{"id": i, "score": 3 - index} for index, i in enumerate((9, 2, 4))]

    monkeypatch.setattr(rec, "retrieve", retrieve)
    client = jev(monkeypatch, [(0.4, 0.9), (1.0, 0.8), (1.5, 0.7)])
    diagnostics = rec.new_report()
    rec.insert_recommendations_for_user(user, num_ranked=2, diagnostics=diagnostics)
    assert client.system_one.call_count == 3
    assert diagnostics["final_order"] == [9, 2]
    assert diagnostics["fallback_reason"] == "no_matches"
    assert diagnostics["status"] == "updated"
    assert [r["decision"] for r in diagnostics["candidates"]] == [
        "retrieval_fallback_no_matches",
        "retrieval_fallback_no_matches",
        "rank_limit",
    ]
    assert all(
        r["ranking_path"] == "confident_low_match" for r in diagnostics["candidates"]
    )
    with Session(database) as db:
        assert db.get(UserRecommendedEvent, (user, 1)).rejected is True
        assert db.get(UserRecommendedEvent, (other, 3)).rank_position == 1


def test_partial_matches_are_not_padded_with_model_rejections(database, monkeypatch):
    user = uuid4()
    monkeypatch.setattr(rec, "retrieve", lambda *args, **kwargs: [{"id": 9}, {"id": 2}])
    jev(monkeypatch, [(3, 0.9), (0.3, 0.8)])
    rec.insert_recommendations_for_user(user, num_ranked=10)
    with Session(database) as db:
        assert db.scalars(
            select(UserRecommendedEvent.event_id).where(
                UserRecommendedEvent.user_id == user
            )
        ).all() == [9]


def test_failed_write_rolls_back_replacement(database, monkeypatch):
    user = uuid4()
    with Session(database) as db:
        db.add(
            UserRecommendedEvent(
                user_id=user, event_id=8, rejected=False, rank_position=1
            )
        )
        db.commit()
    with database.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TRIGGER fail_recs BEFORE INSERT ON user_recommended_events BEGIN SELECT RAISE(ABORT, 'test failure'); END"
        )
    monkeypatch.setattr(rec, "retrieve", lambda *args, **kwargs: [{"id": 2}])
    monkeypatch.setattr(rec, "rank", lambda *args, **kwargs: [{"id": 2}])
    with pytest.raises(IntegrityError):
        rec.insert_recommendations_for_user(user)
    with Session(database) as db:
        assert db.scalars(select(UserRecommendedEvent.event_id)).all() == [8]


def test_empty_candidates_leave_existing_generation_untouched(database, monkeypatch):
    monkeypatch.setattr(rec, "retrieve", lambda *args, **kwargs: [])
    rank = MagicMock()
    monkeypatch.setattr(rec, "rank", rank)
    rec.insert_recommendations_for_user(uuid4())
    rank.assert_not_called()


def test_saved_availability_is_account_scoped_and_reaches_jev(database, monkeypatch):
    user, other = uuid4(), uuid4()
    with Session(database) as db:
        db.add_all(
            [
                UserAvailability(
                    user_id=user, day_of_week=3, start_minute=1020, end_minute=1320
                ),
                UserAvailability(
                    user_id=other, day_of_week=1, start_minute=540, end_minute=600
                ),
            ]
        )
        db.commit()
    assert rec.load_user_details(user)["availability"]["windows"] == [
        {"day_of_week": 3, "start_minute": 1020, "end_minute": 1320}
    ]
    events = [
        {
            **candidates(1)[0],
            "startdate": "2026-12-07",
            "enddate": "2026-12-07",
            "starttime": "18:00:00",
            "endtime": "19:00:00",
        },
        {
            **candidates(2)[0],
            "startdate": "2026-12-02",
            "enddate": "2026-12-02",
            "starttime": "18:00:00",
            "endtime": "19:00:00",
        },
        {**candidates(3)[0], "startdate": "2026-12-02"},
    ]
    client = jev(monkeypatch, [(4, 1), (3, 0.1), (3, 1)])
    assert rec.rank(events, user, number=3) == [{"id": 2}, {"id": 3}, {"id": 1}]
    assert (
        "availability"
        not in client.system_one.call_args_list[0].kwargs["state"]["user"]
    )


def test_retrieval_groups_before_limit_and_uses_saved_schedule(database, monkeypatch):
    from api.recommendation.occurrences import select_occurrences

    user = uuid4()
    with Session(database) as db:
        db.add(
            UserAvailability(
                user_id=user, day_of_week=3, start_minute=1020, end_minute=1320
            )
        )
        for event_id in (1, 2):
            row = db.get(Event, event_id)
            row.name = "Weekly workshop"
            row.starttime, row.endtime = time(18), time(19)
        db.get(Event, 1).startdate = db.get(Event, 1).enddate = date(2026, 12, 1)
        db.get(Event, 2).startdate = db.get(Event, 2).enddate = date(2026, 12, 2)
        db.commit()
        rows = [
            dict(
                id=e.id,
                name=e.name,
                description=e.description,
                venue=e.venue,
                organizer=e.organizer,
                startdate=e.startdate,
                enddate=e.enddate,
                starttime=e.starttime,
                endtime=e.endtime,
                score=100 - e.id,
            )
            for e in db.scalars(select(Event)).all()
        ]
    captured = []

    class CandidateSession(Session):
        def execute(self, statement, *args, **kwargs):
            if statement.get_execution_options().get("yield_per"):
                captured.append(statement)
                return SimpleNamespace(mappings=lambda: iter(rows))
            return super().execute(statement, *args, **kwargs)

    monkeypatch.setattr(rec, "SessionLocal", lambda: CandidateSession(database))
    diagnostics = rec.new_report()
    result = rec.retrieve(user, number=2, diagnostics=diagnostics)
    assert result == select_occurrences(
        rows,
        [rec.AvailabilityWindow(day_of_week=3, start_minute=1020, end_minute=1320)],
        2,
    )
    assert result[0]["id"] == 2
    assert captured[0]._limit_clause is None
    assert "score" in captured[0].selected_columns
    client = jev(monkeypatch, [(2, 0.1), (4, 1)])
    diagnostics = rec.new_report()
    rec.insert_recommendations_for_user(
        user, num_retrieved=2, num_ranked=2, diagnostics=diagnostics
    )
    assert client.system_one.call_count == 2
    assert diagnostics["status"] == "updated"
    assert diagnostics["final_order"] == [2, 3]
    records = {r["event_id"]: r for r in diagnostics["candidates"]}
    assert records[1]["decision"] == "other_occurrence"
    assert records[1]["selected_occurrence_id"] == 2
    assert records[2]["decision"] == "uncertain_fallback"
    assert records[2]["jev_score"] == 2
    assert records[2]["jev_confidence"] == 0.1
    assert records[2]["availability"] == "fits"
    assert records[2]["final_rank"] == 1
    assert diagnostics["requests_attempted"] == diagnostics["responses_received"] == 2
    assert diagnostics["usage"]["input_tokens"] is None
    assert diagnostics["usage"]["output_tokens"] is None
    assert diagnostics["usage"]["complete"] is False
    assert str(user) not in json.dumps(diagnostics)
    assert (
        "starttime" not in client.system_one.call_args_list[0].kwargs["state"]["event"]
    )
    with Session(database) as db:
        assert db.scalars(
            select(UserRecommendedEvent.event_id)
            .where(UserRecommendedEvent.user_id == user)
            .order_by(UserRecommendedEvent.rank_position)
        ).all() == [2, 3]

    # A first-generation outage must preserve the same grouped schedule order.
    with Session(database) as db:
        db.execute(
            rec.delete(UserRecommendedEvent).where(UserRecommendedEvent.user_id == user)
        )
        db.commit()
    monkeypatch.setattr(
        rec, "rank", MagicMock(side_effect=rec.RecommendationScoringError())
    )
    diagnostics = rec.new_report()
    rec.insert_recommendations_for_user(
        user, num_retrieved=2, num_ranked=2, diagnostics=diagnostics
    )
    assert diagnostics["status"] == "updated"
    assert diagnostics["final_order"] == [2, 3]
    assert (
        next(r for r in diagnostics["candidates"] if r["event_id"] == 2)["decision"]
        == "retrieval_fallback_scoring_failure"
    )
    with Session(database) as db:
        assert db.scalars(
            select(UserRecommendedEvent.event_id)
            .where(UserRecommendedEvent.user_id == user)
            .order_by(UserRecommendedEvent.rank_position)
        ).all() == [2, 3]


def test_cli_report_flag_writes_private_json_without_account_or_exception_payload(
    database, monkeypatch, tmp_path
):
    user = uuid4()
    report_path = tmp_path / "ranking.json"
    calls = []

    def generate(owner, *, diagnostics):
        calls.append(owner)
        diagnostics.update(status="updated", final_order=[1])

    monkeypatch.setattr(rec, "insert_recommendations_for_user", generate)
    rec.main([str(user), "--report", str(report_path)])
    assert calls == [user]
    saved = json.loads(report_path.read_text())
    assert saved["status"] == "updated"
    assert saved["model"] == "jev-latest"
    assert str(user) not in report_path.read_text()
    assert report_path.stat().st_mode & 0o777 == 0o600

    def fail(*args, **kwargs):
        raise RuntimeError("secret-account-payload")

    monkeypatch.setattr(rec, "insert_recommendations_for_user", fail)
    with pytest.raises(RuntimeError):
        rec.main([str(user), "--report", str(report_path)])
    saved = json.loads(report_path.read_text())
    assert saved["status"] == "failed"
    assert saved["error_type"] == "RuntimeError"
    assert "secret-account-payload" not in report_path.read_text()


def test_unwritable_report_destination_fails_before_generation(
    database, monkeypatch, tmp_path
):
    generate = MagicMock()
    monkeypatch.setattr(rec, "insert_recommendations_for_user", generate)
    with pytest.raises(OSError):
        rec.main([str(uuid4()), "--report", str(tmp_path)])
    generate.assert_not_called()


def test_cached_scores_rerank_budget_and_availability_without_creating_jev_client(
    database, monkeypatch
):
    user = uuid4()
    seed_preferences(database, user)
    details = rec.load_user_details(user)
    details["preferences"]["budget"] = "over_200"
    monkeypatch.setattr(rec, "load_user_details", lambda _: details)
    values = [
        {
            **candidates(1)[0],
            "price": 100,
            "startdate": "2026-12-07",
            "enddate": "2026-12-07",
            "starttime": "18:00:00",
            "endtime": "19:00:00",
        },
        {
            **candidates(2)[0],
            "price": 10,
            "startdate": "2026-12-02",
            "enddate": "2026-12-02",
            "starttime": "18:00:00",
            "endtime": "19:00:00",
        },
    ]
    client = jev(monkeypatch, [(3, 0.9), (3, 0.9)])
    assert rec.rank(values, user, 2) == [{"id": 1}, {"id": 2}]
    assert client.system_one.call_count == 2
    forbidden_client = MagicMock(side_effect=AssertionError("No paid call expected"))
    monkeypatch.setattr(rec, "TypeSafeClient", forbidden_client)
    details["preferences"]["budget"] = "under_25"
    report = rec.new_report()
    report["candidates"] = [{"event_id": i} for i in (1, 2)]
    assert rec.rank(values, user, 2, diagnostics=report) == [{"id": 2}, {"id": 1}]
    assert report["cache"] == {"enabled": True, "hits": 2, "misses": 0}
    assert report["requests_attempted"] == report["responses_received"] == 0
    assert report["usage"]["input_tokens"] == report["usage"]["output_tokens"] == 0
    assert report["usage"]["complete"] is True
    assert all(row["score_source"] == "cache" for row in report["candidates"])
    assert all("usage" not in row for row in report["candidates"])
    details["availability"]["windows"] = [
        {"day_of_week": 1, "start_minute": 1020, "end_minute": 1200}
    ]
    assert rec.rank(values, user, 2) == [{"id": 1}, {"id": 2}]
    forbidden_client.assert_not_called()


@pytest.mark.parametrize(
    "change",
    [
        "age",
        "interests",
        "history",
        "weights",
        "description",
        "tags",
        "adult",
        "model",
        "prompt",
        "rubric",
    ],
)
def test_changed_semantic_evidence_invalidates_cached_scores(
    database, monkeypatch, change
):
    user = uuid4()
    seed_preferences(database, user)
    details = rec.load_user_details(user)
    monkeypatch.setattr(rec, "load_user_details", lambda _: details)
    values = [
        {**candidates(1)[0], "description": "Art exhibition", "eighteenplus": False}
    ]
    jev(monkeypatch, [(3, 0.9)])
    rec.rank(values, user, 1)
    if change == "age":
        details["preferences"]["age_group"] = "30_39"
    elif change == "interests":
        details["selected_interests"] = ["Music"]
    elif change == "history":
        details["top_events"] = [{"name": "Concert", "tags": ["Music"]}]
    elif change == "weights":
        details["top_tags"][0]["weight"] = 0.5
    elif change == "description":
        values[0]["description"] = "New content"
    elif change == "tags":
        values[0]["tags"] = ["Music"]
    elif change == "adult":
        values[0]["eighteenplus"] = True
    elif change == "model":
        monkeypatch.setattr(rec, "MODEL", "different-model")
    elif change == "prompt":
        monkeypatch.setattr(rec, "PROMPT_VERSION", "different-prompt")
    else:
        monkeypatch.setattr(
            rec,
            "CONTENT_QUESTION",
            {**rec.CONTENT_QUESTION, "instructions": "Different rubric"},
        )
    client = jev(monkeypatch, [(2, 0.9)])
    report = rec.new_report()
    rec.rank(values, user, 1, diagnostics=report)
    assert client.system_one.call_count == 1
    assert report["cache"] == {"enabled": True, "hits": 0, "misses": 1}
    with Session(database) as db:
        rows = db.scalars(select(RecommendationScore)).all()
        assert len(rows) == 1  # Replace stale versions instead of accumulating history.
        assert rows[0].score == 2


def test_cache_is_account_scoped_and_only_new_candidates_are_scored(
    database, monkeypatch
):
    user, other = uuid4(), uuid4()
    seed_preferences(database, user)
    seed_preferences(database, other)
    jev(monkeypatch, [(3, 0.9)])
    rec.rank(candidates(1), user, 1)
    client = jev(monkeypatch, [(4, 0.9)])
    rec.rank(candidates(1, 2), user, 2)
    assert client.system_one.call_count == 1
    assert client.system_one.call_args.kwargs["state"]["event"]["name"] == "Event 2"
    client = jev(monkeypatch, [(1, 0.9)])
    rec.rank(candidates(1), other, 1)
    assert client.system_one.call_count == 1
    with Session(database) as db:
        assert db.get(RecommendationScore, (user, 1)).score == 3
        assert db.get(RecommendationScore, (other, 1)).score == 1


@pytest.mark.parametrize("age_hours", [24, 25, -1])
def test_expired_or_future_cache_entries_are_rescored(database, monkeypatch, age_hours):
    user = uuid4()
    jev(monkeypatch, [(3, 0.9)])
    rec.rank(candidates(1), user, 1)
    with Session(database) as db:
        db.get(RecommendationScore, (user, 1)).created_at = datetime.now(
            UTC
        ) - timedelta(hours=age_hours)
        db.commit()
    client = jev(monkeypatch, [(2, 0.9)])
    rec.rank(candidates(1), user, 1)
    assert client.system_one.call_count == 1


def test_bypass_cache_neither_reads_nor_populates_it(database, monkeypatch):
    user = uuid4()
    jev(monkeypatch, [(3, 0.9)])
    rec.rank(candidates(1), user, 1)
    client = jev(monkeypatch, [(1, 0.9)])
    report = rec.new_report()
    assert rec.rank(candidates(1), user, 1, use_cache=False, diagnostics=report) == []
    assert client.system_one.call_count == 1
    assert report["cache"]["enabled"] is False
    with Session(database) as db:
        assert db.get(RecommendationScore, (user, 1)).score == 3


def test_cli_no_cache_flag_is_forwarded_without_paid_calls(
    database, monkeypatch, tmp_path
):
    def generate(owner, **options):
        assert options["use_cache"] is False
        options["diagnostics"].update(status="updated", final_order=[])

    monkeypatch.setattr(rec, "insert_recommendations_for_user", generate)
    rec.main([str(uuid4()), "--no-cache", "--report", str(tmp_path / "report.json")])


def test_cache_read_failure_does_not_silently_make_paid_calls(database, monkeypatch):
    client = jev(monkeypatch, [(3, 0.9)])
    monkeypatch.setattr(
        rec, "load_scores", MagicMock(side_effect=RuntimeError("private-db-error"))
    )
    report = rec.new_report()
    with pytest.raises(rec.RecommendationScoringError):
        rec.rank(candidates(1), uuid4(), 1, diagnostics=report)
    client.__enter__.assert_not_called()
    assert report["requests_attempted"] == 0
    assert report["scoring_error_type"] == "RuntimeError"
    assert "private-db-error" not in json.dumps(report)


def test_failed_partial_run_does_not_cache_partial_or_invalid_scores(
    database, monkeypatch
):
    user = uuid4()
    jev(monkeypatch, [(3, 0.9), (float("nan"), 0.9)])
    with pytest.raises(rec.RecommendationScoringError):
        rec.rank(candidates(1, 2), user, 2)
    with Session(database) as db:
        assert db.scalars(select(RecommendationScore)).all() == []


def test_report_records_partial_scoring_failure_without_extra_requests(
    database, monkeypatch
):
    diagnostics = rec.new_report()
    diagnostics["candidates"] = [
        dict(event_id=i, decision="pending_scoring", final_rank=None) for i in (1, 2)
    ]
    client = jev(monkeypatch, [(4, 0.8), RuntimeError("sensitive-response")])
    responses = list(client.system_one.side_effect)
    responses[0].usage = SimpleNamespace(input_tokens=120, output_tokens=8)
    client.system_one.side_effect = responses
    with pytest.raises(rec.RecommendationScoringError):
        rec.rank(candidates(1, 2), uuid4(), number=2, diagnostics=diagnostics)
    assert client.system_one.call_count == 2
    assert diagnostics["scoring_status"] == "failed"
    assert diagnostics["requests_attempted"] == 2
    assert diagnostics["responses_received"] == 1
    assert diagnostics["usage"]["input_tokens"] == 120
    assert diagnostics["usage"]["output_tokens"] == 8
    assert diagnostics["usage"]["complete"] is False
    assert diagnostics["candidates"][0]["jev_score"] == 4
    assert diagnostics["candidates"][0]["decision"] == "scoring_run_failed"
    assert diagnostics["candidates"][1]["decision"] == "not_scored_after_failure"
    assert "sensitive-response" not in json.dumps(diagnostics)


@pytest.mark.parametrize(
    "counts, expected",
    [
        ([(120, 8), (80, 5)], (200, 13, 2, 2, True)),
        ([(0, 0), (0, 0)], (0, 0, 2, 2, True)),
        ([(120, None), (None, 5)], (120, 5, 1, 1, False)),
        ([(None, None), (None, None)], (None, None, 0, 0, False)),
        ([(-1, True), ("80", 5)], (None, 5, 0, 1, False)),
    ],
)
def test_report_records_jev_tokens_without_extra_calls(
    database, monkeypatch, counts, expected
):
    client = jev(monkeypatch, [(4, 0.8), (3, 0.8)])
    responses = list(client.system_one.side_effect)
    for response, (input_tokens, output_tokens) in zip(responses, counts):
        response.usage = SimpleNamespace(
            input_tokens=input_tokens, output_tokens=output_tokens
        )
    client.system_one.side_effect = responses
    report = rec.new_report()
    report["candidates"] = [{"event_id": i} for i in (1, 2)]

    result = rec.rank(candidates(1, 2), uuid4(), number=2, diagnostics=report)

    assert [event["id"] for event in result] == [1, 2]
    assert client.system_one.call_count == 2
    assert report["responses_received"] == report["requests_attempted"] == 2
    assert tuple(report["usage"].values()) == expected
    if expected[-1]:
        assert report["batches"][0]["usage"] == {
            "input_tokens": counts[0][0],
            "output_tokens": counts[0][1],
        }
    json.dumps(report, allow_nan=False)


def test_report_marks_confident_exclusion_and_rank_limit(database, monkeypatch):
    diagnostics = rec.new_report()
    diagnostics["candidates"] = [dict(event_id=i, final_rank=None) for i in (1, 2, 3)]
    jev(monkeypatch, [(4, 0.9), (3, 0.9), (0, 0.9)])
    assert rec.rank(
        candidates(1, 2, 3), uuid4(), number=1, diagnostics=diagnostics
    ) == [{"id": 1}]
    assert [r["decision"] for r in diagnostics["candidates"]] == [
        "confident_match",
        "rank_limit",
        "confident_low_match",
    ]


def test_recommendation_endpoint_hides_finished_and_started_records_but_labels_ongoing(
    database,
):
    user = uuid4()
    with Session(database) as db:
        for event_id in range(1, 7):
            db.add(
                UserRecommendedEvent(
                    user_id=user,
                    event_id=event_id,
                    rejected=False,
                    rank_position=event_id,
                )
            )
        finished = db.get(Event, 1)
        finished.startdate = finished.enddate = date(2026, 11, 25)
        started = db.get(Event, 2)
        started.startdate = started.enddate = date(2026, 11, 26)
        started.starttime, started.endtime = time(16), time(20)
        exhibition = db.get(Event, 3)
        exhibition.name, exhibition.startdate = "Art exhibition", date(2026, 10, 24)
        for event_id in (4, 6):
            row = db.get(Event, event_id)
            row.startdate = date(2026, 10, 24)
        db.get(Event, 4).description = "Weekly drop-in sessions run on Sundays"
        db.get(Event, 6).name = "Classical Series Package"
        db.commit()

        class AsyncDB:
            async def execute(self, statement):
                return db.execute(statement)

        served = asyncio.run(
            get_recommended_events(user={"sub": str(user)}, db=AsyncDB())
        )
        assert [(e["id"], e["recommendation_status"]) for e in served] == [
            (3, "ongoing"),
            (5, "upcoming"),
        ]
        assert len(db.scalars(select(UserRecommendedEvent)).all()) == 6


@pytest.mark.parametrize(
    "topic,window,endtime,ongoing,score,expected",
    [
        ("Tech", (3, 1020, 1320), "19:00:00", False, 1.61, "supported_borderline"),
        ("Tech", (1, 1020, 1320), "19:00:00", False, 1.61, "confident_low_match"),
        ("Tech", None, "19:00:00", False, 1.61, "confident_low_match"),
        ("Tech", (3, 1020, 1320), None, False, 1.61, "confident_low_match"),
        ("Tech", (3, 1020, 1320), "19:00:00", True, 1.61, "confident_low_match"),
        ("Free", (3, 1020, 1320), "19:00:00", False, 1.61, "confident_low_match"),
        ("Tech", (3, 1020, 1320), "19:00:00", False, 1.49, "confident_low_match"),
    ],
)
def test_borderline_rule_requires_actual_saved_schedule_and_selected_topic(
    database, monkeypatch, topic, window, endtime, ongoing, score, expected
):
    user = uuid4()
    with Session(database) as db:
        db.add(Tag(id=3, name=topic))
        db.commit()
    seed_preferences(database, user, tag_id=3)
    if window:
        with Session(database) as db:
            db.add(
                UserAvailability(
                    user_id=user,
                    day_of_week=window[0],
                    start_minute=window[1],
                    end_minute=window[2],
                )
            )
            db.commit()
    values = [
        {
            "id": 1,
            "name": "Topic session",
            "tags": [topic],
            "startdate": "2026-12-02",
            "enddate": "2026-12-02",
            "starttime": "18:00:00",
            "endtime": endtime,
            "recommendation_status": "ongoing" if ongoing else "upcoming",
        }
    ]
    diagnostics = rec.new_report()
    diagnostics["candidates"] = [{"event_id": 1, "final_rank": None}]
    client = jev(monkeypatch, [(score, 0.5)])
    result = rec.rank(values, user, number=10, diagnostics=diagnostics)
    assert result == ([{"id": 1}] if expected == "supported_borderline" else [])
    assert diagnostics["candidates"][0]["decision"] == expected
    assert client.system_one.call_count == 1


@pytest.fixture
def feedback_api(database):
    from api.routers import rejections
    from fastapi import FastAPI

    user = uuid4()
    db = Session(database)
    db.add_all(
        [
            UserRecommendedEvent(
                user_id=user, event_id=i, rejected=False, rank_position=i
            )
            for i in (1, 2)
        ]
    )
    db.add(EventSaved(user_id=user, event_id=1, timestamp=datetime(2026, 11, 1)))
    db.commit()

    class AsyncDB:
        fail_commit = False

        async def execute(self, statement, parameters=None):
            return db.execute(statement, parameters)

        async def refresh(self, row):
            db.refresh(row)

        def add(self, row):
            db.add(row)

        async def delete(self, row):
            db.delete(row)

        async def commit(self):
            if self.fail_commit:
                raise OperationalError("test", {}, Exception("simulated failure"))
            db.commit()

        async def rollback(self):
            db.rollback()

    adapter = AsyncDB()
    app = FastAPI()
    app.include_router(rejections.router)

    async def current_user():
        return {"sub": str(user)}

    async def current_db():
        yield adapter

    app.dependency_overrides[rejections.get_current_user] = current_user
    app.dependency_overrides[rejections.get_db] = current_db
    yield app, user, db, adapter
    db.close()


def test_rejection_undo_reasons_and_validation(feedback_api):
    import httpx

    app, user, db, adapter = feedback_api

    async def exercise():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            path = "/users/me/recommended-events/1/rejected"
            response = await client.put(path)
            assert response.status_code == 200
            assert response.json() == {"event_id": 1, "rejected": True, "reason": None}
            assert db.get(UserRecommendedEvent, (user, 1)).rejected
            for reason in ("not_interested", "date", "location", "price"):
                assert (await client.put(path, json={"reason": reason})).json()[
                    "reason"
                ] == reason
            # A repeated hide request must not erase a previously supplied reason.
            assert (await client.put(path)).json()["reason"] == "price"
            assert (
                await client.put(path, json={"reason": "unknown"})
            ).status_code == 422
            assert (
                await client.put(path, json={"user_id": str(uuid4())})
            ).status_code == 422
            assert (
                await client.put("/users/me/recommended-events/3/rejected")
            ).status_code == 404
            assert (await client.delete(path)).json()["rejected"] is False
            assert (await client.delete(path)).status_code == 200
            assert db.get(EventRejection, (user, 1)) is None
            recommendation = db.get(UserRecommendedEvent, (user, 1))
            assert not recommendation.rejected
            assert recommendation.rank_position == 1
            assert db.get(EventSaved, (user, 1)) is not None
            adapter.fail_commit = True
            assert (await client.put(path)).status_code == 500
            assert db.get(EventRejection, (user, 1)) is None
            assert not db.get(UserRecommendedEvent, (user, 1)).rejected

    asyncio.run(exercise())


def test_feedback_survives_ranking_removal_and_is_account_scoped(feedback_api):
    import httpx

    app, user, db, _ = feedback_api
    other = uuid4()
    db.add(
        UserRecommendedEvent(user_id=other, event_id=3, rejected=False, rank_position=1)
    )
    db.commit()

    async def exercise():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            assert (
                await client.put("/users/me/recommended-events/3/rejected")
            ).status_code == 404
            path = "/users/me/recommended-events/1/rejected"
            await client.put(path, json={"reason": "date"})
            db.delete(db.get(UserRecommendedEvent, (user, 1)))
            db.commit()
            assert db.get(EventRejection, (user, 1)).reason == "date"
            assert (
                await client.put(path, json={"reason": "location"})
            ).status_code == 200
            assert (await client.delete(path)).status_code == 200
            assert db.get(EventRejection, (user, 1)) is None
            assert not db.get(UserRecommendedEvent, (other, 3)).rejected

    asyncio.run(exercise())


def test_durable_feedback_excluded_by_reader_and_generation(database, monkeypatch):
    user = uuid4()
    seed_preferences(database, user)
    with Session(database) as db:
        # Simulate a stale writer that left a visible recommendation flag behind.
        db.add(EventRejection(user_id=user, event_id=1, reason="date"))
        db.add(
            UserRecommendedEvent(
                user_id=user, event_id=1, rejected=False, rank_position=1
            )
        )
        db.commit()

        class AsyncDB:
            async def execute(self, statement):
                return db.execute(statement)

        assert (
            asyncio.run(get_recommended_events(user={"sub": str(user)}, db=AsyncDB()))
            == []
        )
    monkeypatch.setattr(rec, "retrieve", lambda owner, number: [{"id": 1}, {"id": 2}])
    monkeypatch.setattr(rec, "rank", lambda *args, **kwargs: [{"id": 1}, {"id": 2}])
    rec.insert_recommendations_for_user(user)
    with Session(database) as db:
        assert db.get(EventRejection, (user, 1)).reason == "date"
        assert db.get(UserRecommendedEvent, (user, 2)).rank_position == 2

        class AsyncDB:
            async def execute(self, statement):
                return db.execute(statement)

        assert [
            row["id"]
            for row in asyncio.run(
                get_recommended_events(user={"sub": str(user)}, db=AsyncDB())
            )
        ] == [2]


def test_calendar_exclusion_in_retrieval_is_scoped_and_precedes_grouping(
    database, monkeypatch
):
    from sqlalchemy.sql import visitors
    from sqlalchemy.sql.selectable import Subquery

    user, other = uuid4(), uuid4()
    with Session(database) as db:
        db.add_all(
            [
                CalendarEvent(user_id=user, event_id=1),
                CalendarEvent(user_id=other, event_id=3),
                EventSaved(user_id=user, event_id=2, timestamp=datetime(2026, 11, 1)),
            ]
        )
        db.commit()
    captured = []

    class CandidateSession(Session):
        def execute(self, statement, *args, **kwargs):
            if statement.get_execution_options().get("yield_per"):
                captured.append(statement)
                return SimpleNamespace(mappings=lambda: iter([]))
            return super().execute(statement, *args, **kwargs)

    monkeypatch.setattr(rec, "SessionLocal", lambda: CandidateSession(database))
    rec.retrieve(user, number=1)
    eligible = next(
        node
        for node in visitors.iterate(captured[0])
        if isinstance(node, Subquery) and node.name == "filtered_events"
    )
    # Execute the actual eligibility SQL separately from PostgreSQL-only scoring functions.
    with Session(database) as db:
        ids = db.scalars(eligible.element).all()
    assert 1 not in ids
    assert 2 in ids  # Saving alone is not calendar membership.
    assert 3 in ids  # Another user's calendar is irrelevant.


def test_calendar_changes_filter_stored_results_without_regeneration(database):
    user, other = uuid4(), uuid4()
    with Session(database) as db:
        db.add_all(
            [
                UserRecommendedEvent(
                    user_id=user, event_id=i, rejected=False, rank_position=position
                )
                for position, i in enumerate((3, 1, 2), start=1)
            ]
        )
        db.add_all(
            [
                CalendarEvent(user_id=user, event_id=1),
                CalendarEvent(user_id=other, event_id=2),
                EventSaved(user_id=user, event_id=3, timestamp=datetime(2026, 11, 1)),
            ]
        )
        db.commit()

        class AsyncDB:
            async def execute(self, statement):
                return db.execute(statement)

        def ids():
            rows = asyncio.run(
                get_recommended_events(user={"sub": str(user)}, db=AsyncDB())
            )
            return [row["id"] for row in rows]

        assert ids() == [3, 2]
        db.delete(db.get(CalendarEvent, (user, 1)))
        db.commit()
        assert ids() == [3, 1, 2]
        assert db.get(UserRecommendedEvent, (user, 1)).rejected is False
        assert db.get(EventRejection, (user, 1)) is None


def test_calendar_rechecked_before_jev_and_after_scoring(database, monkeypatch):
    user = uuid4()
    seed_preferences(database, user)
    with Session(database) as db:
        db.add(CalendarEvent(user_id=user, event_id=1))
        db.commit()
    # Simulate adding event 1 after retrieval but before loading model inputs.
    monkeypatch.setattr(rec, "retrieve", lambda *args, **kwargs: [{"id": 1}, {"id": 2}])
    client = jev(monkeypatch, [(4, 0.9)])
    answer = next(client.system_one.side_effect)

    def score(*args, **kwargs):
        # Event 2 is added while its scoring request is in flight.
        with Session(database) as db:
            db.add(CalendarEvent(user_id=user, event_id=2))
            db.commit()
        return answer

    client.system_one.side_effect = score
    rec.insert_recommendations_for_user(user)
    assert client.system_one.call_count == 1
    with Session(database) as db:
        assert (
            db.scalars(
                select(UserRecommendedEvent).where(UserRecommendedEvent.user_id == user)
            ).all()
            == []
        )
        assert db.scalars(select(EventRejection)).all() == []


def test_budget_is_local_account_scoped_and_recorded_without_extra_jev_calls(
    database, monkeypatch
):
    user, other = uuid4(), uuid4()
    seed_preferences(database, user)
    seed_preferences(database, other)
    with Session(database) as db:
        db.get(UserPreferences, (other,)).budget = "over_200"
        db.commit()
    values = candidates(1, 2)
    values[0]["price"], values[1]["price"] = 10, 100
    report = rec.new_report()
    report["candidates"] = [{"event_id": i} for i in (1, 2)]
    client = jev(monkeypatch, [(3, 0.9), (3.05, 0.9)])
    assert rec.rank(values, user, 2, diagnostics=report) == [{"id": 1}, {"id": 2}]
    assert client.system_one.call_count == 2
    state = client.system_one.call_args_list[0].kwargs["state"]
    assert "budget" not in state["user"]
    assert "preferences" not in state["user"]
    assert "price" not in state["event"]
    assert values[0]["price"] == 10  # Semantic payload shaping must not mutate inputs.
    first, second = report["candidates"]
    assert first["budget_status"] == "within_budget"
    assert second["budget_status"] == "above_budget"
    assert second["budget_fit"] == 0.25
    assert first["budget_adjusted_score"] > second["budget_adjusted_score"]
    assert first["jev_score"] == 3
    jev(monkeypatch, [(3, 0.9), (3.05, 0.9)])
    assert rec.rank(values, other, 2) == [{"id": 2}, {"id": 1}]


def test_retrieval_budget_feature_uses_only_the_requested_accounts_preference(
    database, monkeypatch
):
    user, other = uuid4(), uuid4()
    seed_preferences(database, user)
    seed_preferences(database, other)
    with Session(database) as db:
        db.get(UserPreferences, (other,)).budget = "over_200"
        db.get(Event, 1).price = 100
        db.get(Event, 2).price = None
        db.commit()
    queries = []

    class CandidateSession(Session):
        def execute(self, statement, *args, **kwargs):
            if statement.get_execution_options().get("yield_per"):
                queries.append(statement)
                return SimpleNamespace(mappings=lambda: iter([]))
            return super().execute(statement, *args, **kwargs)

    monkeypatch.setattr(rec, "SessionLocal", lambda: CandidateSession(database))
    rec.retrieve(user, diagnostics=rec.new_report())
    rec.retrieve(other, diagnostics=rec.new_report())
    with Session(database) as db:
        assert (
            db.scalar(
                select(queries[0].selected_columns.feature_price).where(Event.id == 1)
            )
            == 0.25
        )
        assert (
            db.scalar(
                select(queries[1].selected_columns.feature_price).where(Event.id == 1)
            )
            == 1
        )
        assert (
            db.scalar(
                select(queries[0].selected_columns.feature_price).where(Event.id == 2)
            )
            == 0.5
        )


def test_synthetic_art_culture_over_budget_events_remain_eligible_and_sort_by_fit(
    database, monkeypatch
):
    """Exercise real ranking and persistence with equally relevant mocked judgments."""
    user = uuid4()
    seed_preferences(database, user)
    prices = {1: 20, 2: 30, 3: 50, 4: 100, 5: None}
    with Session(database) as db:
        culture = Tag(id=3, name="Culture")
        db.add(culture)
        db.add(UserPreferenceTag(user_id=user, tag_id=3))
        db.add(
            UserAvailability(
                user_id=user, day_of_week=3, start_minute=1020, end_minute=1260
            )
        )
        art = db.get(Tag, 1)
        for event_id, price in prices.items():
            row = db.get(Event, event_id)
            row.name = f"Synthetic Art/Culture workshop {event_id}"
            row.price = price
            row.tags = [art, culture]
            row.startdate = row.enddate = date(2026, 12, 2)
            row.starttime, row.endtime = time(18), time(19)
        db.commit()
    # Deliberately start expensive-first to prove final ranking applies the policy.
    ids = [4, 5, 2, 3, 1]
    monkeypatch.setattr(
        rec, "retrieve", lambda *args, **kwargs: [{"id": i} for i in ids]
    )
    client = jev(monkeypatch, [(3, 0.9)] * len(ids))
    report = rec.new_report()
    report["candidates"] = [{"event_id": i} for i in ids]
    rec.insert_recommendations_for_user(user, num_ranked=5, diagnostics=report)
    assert report["status"] == "updated"
    assert report["final_order"] == [1, 2, 5, 3, 4]
    assert client.system_one.call_count == 5  # All are mocks; no service requests.
    records = {row["event_id"]: row for row in report["candidates"]}
    for event_id in (2, 3, 4):
        assert records[event_id]["budget_status"] == "above_budget"
        assert records[event_id]["decision"] == "confident_match"
        assert records[event_id]["interest_matches"] == ["Art", "Culture"]
        assert records[event_id]["availability"] == "fits"
    assert records[1]["budget_adjusted_score"] == 3.125
    assert records[2]["budget_adjusted_score"] == pytest.approx(3.0833333333)
    assert records[3]["budget_adjusted_score"] == 3
    assert records[4]["budget_adjusted_score"] == 2.9375
    assert records[5]["budget_status"] == "unknown_price"
    assert records[5]["budget_adjustment"] == 0
    with Session(database) as db:
        persisted = db.scalars(
            select(UserRecommendedEvent.event_id)
            .where(UserRecommendedEvent.user_id == user)
            .order_by(UserRecommendedEvent.rank_position)
        ).all()
        assert persisted == report["final_order"]
        assert db.get(UserPreferences, user).budget == "under_25"


def test_settings_queue_only_changes_and_rollback_together(feedback_api):
    import httpx
    from api.routers import availability, recommendation_refresh, users

    app, user, db, adapter = feedback_api
    app.include_router(users.router)
    app.include_router(availability.router)
    app.include_router(recommendation_refresh.router)

    def version():
        db.expire_all()
        job = db.get(RecommendationRefresh, user)
        return job.requested_version if job else 0

    async def exercise():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            path = "/users/me/recommendation-refresh"
            assert (await client.get(path)).json()["status"] == "idle"
            assert version() == 0
            payload = {
                "age_group": "20_29",
                "budget": "under_25",
                "interest_tag_ids": [1, 2],
            }
            assert (
                await client.put("/users/me/preferences", json=payload)
            ).status_code == 200
            assert version() == 1
            assert (
                await client.put(
                    "/users/me/preferences",
                    json={**payload, "interest_tag_ids": [2, 1]},
                )
            ).status_code == 200
            assert version() == 1  # Reordering tags is not a changed preference.
            payload["budget"] = "free"
            assert (
                await client.put("/users/me/preferences", json=payload)
            ).status_code == 200
            assert version() == 2
            schedule = {
                "windows": [
                    {"day_of_week": 3, "start_minute": 1020, "end_minute": 1200}
                ]
            }
            assert (
                await client.put("/users/me/availability", json=schedule)
            ).status_code == 200
            assert version() == 3
            assert (
                await client.put("/users/me/availability", json=schedule)
            ).status_code == 200
            assert version() == 3
            assert (await client.get(path)).json()["status"] == "updating"
            assert (await client.post(path)).json()["requested_version"] == 3
            # A failed commit must roll back BOTH the settings and queued version.
            adapter.fail_commit = True
            assert (
                await client.put(
                    "/users/me/preferences", json={**payload, "budget": "under_25"}
                )
            ).status_code == 500
            assert version() == 3
            assert db.get(UserPreferences, user).budget == "free"
            adapter.fail_commit = False
            assert (
                await client.put(
                    "/users/me/preferences", json={**payload, "interest_tag_ids": [999]}
                )
            ).status_code == 422
            assert version() == 3

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "case", ["newer_settings", "reclaimed_lease", "expired_lease", "current"]
)
def test_refresh_generation_writes_only_while_its_claim_is_current(
    database, monkeypatch, case
):
    from api.recommendation.refresh import Claim

    user = uuid4()
    token = uuid4()
    with Session(database) as db:
        db.add(
            RecommendationRefresh(
                user_id=user,
                requested_version=2 if case == "newer_settings" else 1,
                completed_version=0,
                requested_at=datetime.now(UTC),
                claimed_version=1,
                claim_token=uuid4() if case == "reclaimed_lease" else token,
                lease_expires_at=datetime.now(UTC)
                + timedelta(seconds=-1 if case == "expired_lease" else 120),
            )
        )
        db.add(
            UserRecommendedEvent(
                user_id=user, event_id=2, rejected=False, rank_position=1
            )
        )
        db.commit()
    monkeypatch.setattr(rec, "retrieve", lambda *args, **kwargs: [{"id": 1}])
    monkeypatch.setattr(rec, "rank", lambda *args, **kwargs: [{"id": 1}])
    report = rec.new_report()
    rec.insert_recommendations_for_user(
        user, diagnostics=report, refresh_claim=Claim(user, 1, token)
    )
    with Session(database) as db:
        ids = db.scalars(
            select(UserRecommendedEvent.event_id).where(
                UserRecommendedEvent.user_id == user
            )
        ).all()
    assert ids == ([1] if case == "current" else [2])
    assert report["status"] == ("updated" if case == "current" else "superseded")


def test_refresh_claim_coalescing_failure_and_recovery(database):
    from api.recommendation.refresh import (
        FAILURE_MESSAGE,
        claim_next,
        describe,
        enqueue,
        finish,
    )

    user, other = uuid4(), uuid4()
    db = Session(database)

    class AsyncDB:
        async def execute(self, statement):
            return db.execute(statement)

        async def commit(self):
            db.commit()

    async def exercise():
        adapter = AsyncDB()
        await enqueue(adapter, user)
        await enqueue(adapter, user)
        await adapter.commit()
        db.get(RecommendationRefresh, user).requested_at = datetime.now(UTC)
        db.commit()
        assert await claim_next(adapter) is None  # Debounce rapid writes.
        row = db.get(RecommendationRefresh, user)
        row.requested_at = datetime.now(UTC) - timedelta(seconds=5)
        db.commit()
        claim = await claim_next(adapter)
        assert claim.version == 2
        assert await claim_next(adapter) is None  # Active lease prevents duplicates.
        # Settings change while generation is running: preserve the next pending version.
        await enqueue(adapter, user)
        await adapter.commit()
        await finish(adapter, claim, FAILURE_MESSAGE)
        row = db.get(RecommendationRefresh, user)
        assert describe(row)["status"] == "updating"
        assert row.requested_version == 3 and row.completed_version == 2
        assert row.error is None
        row.requested_at = datetime.now(UTC) - timedelta(seconds=5)
        db.commit()
        next_claim = await claim_next(adapter)
        await finish(adapter, next_claim, FAILURE_MESSAGE)
        assert describe(db.get(RecommendationRefresh, user))["status"] == "failed"
        assert await claim_next(adapter) is None  # No automatic paid retry loop.
        await enqueue(adapter, user)
        await adapter.commit()
        row = db.get(RecommendationRefresh, user)
        row.requested_at = datetime.now(UTC) - timedelta(seconds=5)
        db.commit()
        abandoned = await claim_next(adapter)
        row = db.get(RecommendationRefresh, user)
        row.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()
        recovered = await claim_next(adapter)
        assert recovered.token != abandoned.token
        await finish(adapter, abandoned, FAILURE_MESSAGE)
        assert db.get(RecommendationRefresh, user).claim_token == recovered.token
        await finish(adapter, recovered, None)
        assert describe(db.get(RecommendationRefresh, user))["status"] == "idle"
        assert db.get(RecommendationRefresh, other) is None

    try:
        asyncio.run(exercise())
    finally:
        db.close()


def test_refresh_retry_is_explicit_deduplicated_and_account_scoped(feedback_api):
    import httpx
    from api.recommendation.refresh import FAILURE_MESSAGE
    from api.routers import recommendation_refresh

    app, user, db, _ = feedback_api
    other = uuid4()
    for owner in (user, other):
        db.add(
            RecommendationRefresh(
                user_id=owner,
                requested_version=1,
                completed_version=1,
                requested_at=datetime.now(UTC),
                error=FAILURE_MESSAGE,
            )
        )
    db.commit()
    app.include_router(recommendation_refresh.router)

    async def exercise():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            path = "/users/me/recommendation-refresh"
            assert (await client.get(path)).json()["status"] == "failed"
            assert db.get(RecommendationRefresh, user).requested_version == 1
            response = await client.post(path)
            assert response.status_code == 200
            assert response.headers["cache-control"] == "private, no-store"
            assert response.json()["requested_version"] == 2
            assert (await client.post(path)).json()["requested_version"] == 2
            assert db.get(RecommendationRefresh, other).requested_version == 1

    asyncio.run(exercise())


@pytest.mark.parametrize("failed", [False, True])
def test_refresh_worker_runs_off_loop_and_records_outcome(
    database, monkeypatch, failed
):
    import threading
    from contextlib import asynccontextmanager
    from api.recommendation import refresh

    user = uuid4()
    db = Session(database)
    db.add(
        RecommendationRefresh(
            user_id=user,
            requested_version=1,
            completed_version=0,
            requested_at=datetime.now(UTC) - timedelta(seconds=5),
        )
    )
    db.commit()

    class AsyncDB:
        async def execute(self, statement):
            return db.execute(statement)

        async def commit(self):
            db.commit()

    @asynccontextmanager
    async def factory():
        yield AsyncDB()

    main_thread = threading.get_ident()
    calls = []

    def generate(claim):
        calls.append(claim)
        assert threading.get_ident() != main_thread
        if failed:
            raise RuntimeError("simulated sensitive upstream body")
        return None

    monkeypatch.setattr(refresh, "generate", generate)

    async def exercise():
        claim = await refresh.claim_next(AsyncDB())
        await refresh.run_claim(factory, claim)
        assert calls == [claim]
        row = db.get(RecommendationRefresh, user)
        assert refresh.describe(row)["status"] == ("failed" if failed else "idle")
        assert row.error == (refresh.FAILURE_MESSAGE if failed else None)

    try:
        asyncio.run(exercise())
    finally:
        db.close()


def test_superseded_expired_claim_stays_pending_for_recovery(database):
    from api.recommendation import refresh

    user = uuid4()
    token = uuid4()
    with Session(database) as db:
        db.add(
            RecommendationRefresh(
                user_id=user,
                requested_version=1,
                completed_version=0,
                requested_at=datetime.now(UTC) - timedelta(seconds=10),
                claimed_version=1,
                claim_token=token,
                lease_expires_at=datetime.now(UTC) - timedelta(seconds=1),
            )
        )
        db.commit()

        class AsyncDB:
            async def execute(self, statement):
                return db.execute(statement)

            async def commit(self):
                db.commit()

        async def exercise():
            await refresh.finish(
                AsyncDB(), refresh.Claim(user, 1, token), refresh.SUPERSEDED
            )
            assert (
                refresh.describe(db.get(RecommendationRefresh, user))["status"]
                == "updating"
            )
            assert (await refresh.claim_next(AsyncDB())).version == 1

        asyncio.run(exercise())


def test_evidence_published_returned_and_recomputed_without_diagnostics(
    database, monkeypatch
):
    user, other = uuid4(), uuid4()
    monkeypatch.setattr(rec, "retrieve", lambda *args, **kwargs: [{"id": 1}])
    with Session(database) as db:
        db.add(
            UserPreferences(user_id=user, budget="under_25", onboarding_completed=True)
        )
        db.add(UserPreferenceTag(user_id=user, tag_id=1))
        db.add(
            UserRecommendedEvent(
                user_id=other,
                event_id=1,
                rejected=False,
                rank_position=1,
                evidence={"owner": "other"},
            )
        )
        db.commit()
    client = jev(monkeypatch, [(3.2, 0.9)])
    rec.insert_recommendations_for_user(user)
    with Session(database) as db:
        saved = db.get(UserRecommendedEvent, (user, 1)).evidence
        assert saved["schema_version"] == 1
        assert saved["event_id"] == 1
        assert saved["matched_interests"] == ["Art"]
        assert saved["availability"] == "no_preference"
        assert saved["budget"]["status"] == "within_budget"
        assert saved["content"] == {"score": 3.2, "confidence": 0.9}
        assert saved["ranking_path"] == "confident_match"
        assert saved["temporal_status"] == "upcoming"
        assert db.get(UserRecommendedEvent, (other, 1)).evidence == {"owner": "other"}

        class AsyncDB:
            async def execute(self, statement):
                return db.execute(statement)

        served = asyncio.run(
            get_recommended_events(user={"sub": str(user)}, db=AsyncDB())
        )
        assert served[0]["recommendation_evidence"] == saved
        # Local evidence refreshes while semantic judgments stay cached.
        db.get(UserPreferences, user).budget = "free"
        db.get(Event, 1).price = 20
        db.commit()
    rec.insert_recommendations_for_user(user)
    assert client.system_one.call_count == 1
    with Session(database) as db:
        updated = db.get(UserRecommendedEvent, (user, 1)).evidence
        assert updated["budget"]["status"] == "above_budget"
        assert updated["content"] == saved["content"]


@pytest.mark.parametrize("failure", [False, True])
def test_retrieval_fallback_evidence_does_not_claim_a_semantic_match(
    database, monkeypatch, failure
):
    user = uuid4()
    monkeypatch.setattr(rec, "retrieve", lambda *args, **kwargs: [{"id": 1}])
    jev(monkeypatch, [TimeoutError() if failure else (0.2, 0.9)])
    rec.insert_recommendations_for_user(user)
    with Session(database) as db:
        evidence = db.get(UserRecommendedEvent, (user, 1)).evidence
        assert evidence["ranking_path"] == (
            "retrieval_fallback_scoring_failure"
            if failure
            else "retrieval_fallback_no_matches"
        )
        assert evidence["content"] == (
            {"score": None, "confidence": None}
            if failure
            else {"score": 0.2, "confidence": 0.9}
        )


def test_evidence_distinguishes_unknown_hours_and_nontopic_tags():
    user = {
        "preferences": {"budget": "under_25"},
        "selected_interests": ["Art", "Free", "Student"],
    }
    value = rec.build_evidence(
        {
            "id": 7,
            "tags": ["Art", "Free", "Student"],
            "price": None,
            "recommendation_status": "ongoing",
        },
        user,
        "unknown",
    )
    assert value["matched_interests"] == ["Art"]
    assert value["availability"] == "unknown"
    assert value["budget"]["status"] == "unknown_price"
    assert value["content"] == {"score": None, "confidence": None}
    assert "user_id" not in value


def test_partial_scoring_failure_keeps_existing_evidence(database, monkeypatch):
    user = uuid4()
    old = {"schema_version": 1, "event_id": 1, "ranking_path": "uncertain_fallback"}
    with Session(database) as db:
        db.add(
            UserRecommendedEvent(
                user_id=user, event_id=1, rejected=False, rank_position=1, evidence=old
            )
        )
        db.commit()
    monkeypatch.setattr(rec, "retrieve", lambda *args, **kwargs: [{"id": 1}, {"id": 2}])
    jev(monkeypatch, [(3.5, 0.9), TimeoutError()])
    rec.insert_recommendations_for_user(user)
    with Session(database) as db:
        assert db.get(UserRecommendedEvent, (user, 1)).evidence == old
        assert db.get(UserRecommendedEvent, (user, 2)) is None


def test_recommendation_endpoint_returns_null_evidence_for_legacy_row(database):
    user = uuid4()
    with Session(database) as db:
        db.add(
            UserRecommendedEvent(
                user_id=user, event_id=1, rejected=False, rank_position=1
            )
        )
        db.commit()

        class AsyncDB:
            async def execute(self, statement):
                return db.execute(statement)

        served = asyncio.run(
            get_recommended_events(user={"sub": str(user)}, db=AsyncDB())
        )
        assert served[0]["recommendation_evidence"] is None


def test_partial_failure_first_generation_does_not_publish_partial_content_evidence(
    database, monkeypatch
):
    user = uuid4()
    monkeypatch.setattr(rec, "retrieve", lambda *args, **kwargs: [{"id": 1}, {"id": 2}])
    jev(monkeypatch, [(3.5, 0.9), TimeoutError()])
    rec.insert_recommendations_for_user(user)
    with Session(database) as db:
        records = db.scalars(
            select(UserRecommendedEvent)
            .where(UserRecommendedEvent.user_id == user)
            .order_by(UserRecommendedEvent.rank_position)
        ).all()
        assert [row.event_id for row in records] == [1, 2]
        assert all(
            row.evidence["ranking_path"] == "retrieval_fallback_scoring_failure"
            and row.evidence["content"] == {"score": None, "confidence": None}
            for row in records
        )
        assert db.scalars(select(RecommendationScore)).all() == []
