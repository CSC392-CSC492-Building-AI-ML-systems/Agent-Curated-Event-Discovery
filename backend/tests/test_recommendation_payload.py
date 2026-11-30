"""Compaction preserves content evidence without leaking local constraints."""

import json
from copy import deepcopy
from pathlib import Path

from api.recommendation.payload import compact_event, compact_user
from api.recommendation.ranking import judgment_status, order_candidates


def test_compaction_preserves_age_and_complete_content_without_mutating_sources():
    user = {
        "preferences": {"age_group": "20_29", "budget": "under_25"},
        "selected_interests": ["Art", "Culture"],
        "top_tags": [{"name": "Art", "weight": 0.75}],
        "top_events": [{"name": "An exhibition", "tags": ["Art"]}],
        "availability": {"timezone": "America/Toronto", "windows": []},
    }
    event = {
        "id": 10,
        "name": "Evening exhibition",
        "description": "Complete content evidence. " * 100,
        "tags": ["Art"],
        "eighteenplus": True,
        "startdate": "2026-12-01",
        "enddate": "2026-12-01",
        "starttime": "18:00:00",
        "endtime": "20:00:00",
        "price": 20,
        "recommendation_status": "upcoming",
    }
    original_user, original_event = deepcopy(user), deepcopy(event)

    assert compact_user(user) == {
        "age_group": "20_29",
        "selected_interests": ["Art", "Culture"],
        "weighted_tags": {"Art": 0.75},
        "top_events": user["top_events"],
    }
    assert compact_event(event) == {
        "name": event["name"],
        "description": event["description"],
        "tags": ["Art"],
        "eighteenplus": True,
    }
    assert user == original_user
    assert event == original_event


def test_compaction_accepts_missing_optional_age_and_event_fields():
    assert (
        compact_user(
            {
                "preferences": {},
                "selected_interests": [],
                "top_tags": [],
                "top_events": [],
            }
        )["age_group"]
        is None
    )
    assert compact_event({"id": 1, "name": "Event", "tags": []}) == {
        "name": "Event",
        "tags": [],
    }


def test_recorded_rubric_comparison_keeps_related_exploration_without_wholesale_fallback():
    fixture = (
        Path(__file__).resolve().parents[2]
        / "benchmarks/recommendations/tech-rubric-comparison.json"
    )
    data = json.loads(fixture.read_text())
    rows = data["events"]
    options = {
        "priorities": {row["id"]: row["priority"] for row in rows},
        "supported_ids": {row["id"] for row in rows if row["supported"]},
        "score_adjustments": {row["id"]: row["budget_adjustment"] for row in rows},
    }
    control = order_candidates(
        data["candidate_ids"],
        {row["id"]: (row["control_score"], row["control_confidence"]) for row in rows},
        10,
        **options,
    )
    trial = order_candidates(
        data["candidate_ids"],
        {row["id"]: (row["trial_score"], row["trial_confidence"]) for row in rows},
        10,
        **options,
    )
    assert control == []  # Production would invoke the whole-list retrieval fallback.
    assert trial == data["expected_trial_order"]
    assert all(row["expected_relevance"] > 0 for row in rows if row["id"] in trial)
    # This trial improves the selected list, not confidence calibration.
    assert all(
        judgment_status(row["trial_score"], row["trial_confidence"])
        == "uncertain_fallback"
        for row in rows
        if row["id"] in trial
    )
