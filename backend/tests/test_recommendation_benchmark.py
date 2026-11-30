"""Offline ranking metrics, fixture contracts, and recorded-score replay."""

import json
import sys
from datetime import timedelta

import pytest
from pydantic import ValidationError

from backend.api.recommendation.benchmark import (
    DATASET_PATH,
    Dataset,
    Replay,
    build_report,
    feature_rows,
    main,
    ranking_metrics,
)


@pytest.fixture
def dataset():
    return Dataset.model_validate_json(DATASET_PATH.read_text())


def test_fixture_is_complete_and_report_reproducible(dataset):
    assert (len(dataset.profiles), len(dataset.events), len(dataset.labels)) == (
        5,
        20,
        100,
    )
    report = build_report(dataset)
    assert report == build_report(dataset)
    assert report["replay"] is None
    assert len(report["runs"]) == 15
    assert json.loads(json.dumps(report)) == report


def test_metrics_perfect_and_missing_slots():
    labels = {1: 3, 2: 2, 3: 0}
    assert ranking_metrics([1, 2], labels, 2) == {
        "precision": 1,
        "recall": 1,
        "ndcg": 1,
    }
    assert ranking_metrics([1], labels, 2)["precision"] == 0.5
    assert ranking_metrics([3], labels, 2) == {"precision": 0, "recall": 0, "ndcg": 0}
    assert ranking_metrics([2, 1], labels, 2)["ndcg"] < 1
    assert ranking_metrics([], {1: 0}, 5)["recall"] == 0


@pytest.mark.parametrize("order,k", [([1, 1], 5), ([4], 5), ([1], 0)])
def test_invalid_metric_inputs(order, k):
    with pytest.raises(ValueError):
        ranking_metrics(order, {1: 3}, k)


def test_exclusions_and_unknowns_are_explicit(dataset):
    profile = dataset.profiles[0]
    current = {r["event"]["id"]: r for r in feature_rows(dataset, profile, False)}
    fit = {r["event"]["id"]: r for r in feature_rows(dataset, profile, True)}
    assert current[17]["excluded"] == "Past event"
    assert current[2]["excluded"] == "Rejected"
    assert current[9]["excluded"] is None
    assert fit[9]["excluded"] == "Already on calendar"
    assert fit[20]["features"]["price"] == 0.5
    assert fit[20]["features"]["schedule"] == 0.5
    assert "Within stated budget" not in fit[20]["reasons"]
    assert "Fits usual availability" not in fit[20]["reasons"]


def test_sunday_mapping_and_full_interval_containment(dataset):
    profile = dataset.profiles[1]
    rows = {r["event"]["id"]: r for r in feature_rows(dataset, profile, True)}
    assert rows[13]["features"]["schedule"] == 1  # Sunday 08:00–12:00
    assert rows[14]["features"]["schedule"] == 0  # Saturday evening
    profile.availability = []
    assert all(
        r["features"]["schedule"] == 0.5 for r in feature_rows(dataset, profile, True)
    )


def test_replay_uses_shared_confidence_policy(dataset):
    baseline = build_report(dataset)["runs"][0]["order"]
    first, second, third = baseline[:3]
    replay = Replay(
        schema_version=1,
        dataset_id=dataset.dataset_id,
        model="test-only",
        prompt_version="test",
        records=[
            {
                "profile_id": dataset.profiles[0].id,
                "event_id": first,
                "score": 0,
                "confidence": 1,
            },
            {
                "profile_id": dataset.profiles[0].id,
                "event_id": second,
                "score": 4,
                "confidence": 0.1,
            },
            {
                "profile_id": dataset.profiles[0].id,
                "event_id": third,
                "score": 3,
                "confidence": 0.9,
            },
        ],
    )
    report = build_report(dataset, replay)
    run = next(
        r
        for r in report["runs"]
        if r["profile_id"] == dataset.profiles[0].id and r["strategy"] == "jev_replay"
    )
    assert run["order"] == [third, second, *baseline[3:]]
    assert run["replay_coverage"] == 3
    assert report["replay"]["usage"] is None
    other = next(
        r
        for r in report["runs"]
        if r["profile_id"] == dataset.profiles[1].id and r["strategy"] == "jev_replay"
    )
    assert other["order"] == next(
        r["order"]
        for r in report["runs"]
        if r["profile_id"] == dataset.profiles[1].id
        and r["strategy"] == "current_weights"
    )


@pytest.mark.parametrize(
    "change", ["missing_label", "duplicate_event", "bad_history", "naive_date"]
)
def test_dataset_rejects_inconsistent_fixtures(dataset, change):
    value = dataset.model_dump(mode="json")
    if change == "missing_label":
        value["labels"].pop()
    elif change == "duplicate_event":
        value["events"].append(value["events"][0])
    elif change == "bad_history":
        value["profiles"][0]["history"][0]["event_id"] = 999
    else:
        value["as_of"] = "2026-12-01T12:00:00"
    with pytest.raises(ValidationError):
        Dataset.model_validate(value)


@pytest.mark.parametrize(
    "exclusion", ["calendar", "rejected", "past", "outside_window"]
)
@pytest.mark.parametrize("grade", [1, 2, 3])
def test_reference_labels_cannot_reward_hard_excluded_events(dataset, exclusion, grade):
    value = dataset.model_dump(mode="json")
    profile = value["profiles"][0]
    if exclusion == "calendar":
        event_id = profile["calendar_ids"][0]
    elif exclusion == "rejected":
        event_id = profile["rejected_ids"][0]
    else:
        event_id = value["events"][0]["id"]
        offset = -1 if exclusion == "past" else 30
        value["events"][0]["date"] = (
            dataset.as_of.date() + timedelta(days=offset)
        ).isoformat()
    label = next(
        row
        for row in value["labels"]
        if row["profile_id"] == profile["id"] and row["event_id"] == event_id
    )
    label["relevance"] = grade
    with pytest.raises(ValidationError, match="Hard-excluded events"):
        Dataset.model_validate(value)


def test_replay_rejects_wrong_dataset_and_duplicate_or_unknown_pairs(dataset):
    replay = Replay(
        schema_version=1,
        dataset_id="wrong",
        model="test-only",
        prompt_version="test",
        records=[],
    )
    with pytest.raises(ValueError):
        build_report(dataset, replay)
    replay.dataset_id = dataset.dataset_id
    for records in (
        [{"profile_id": "unknown", "event_id": 1, "score": 3, "confidence": 1}],
        [
            {
                "profile_id": dataset.profiles[0].id,
                "event_id": 1,
                "score": 3,
                "confidence": 1,
            }
        ]
        * 2,
    ):
        with pytest.raises(ValueError):
            build_report(
                dataset,
                replay.model_copy(
                    update={
                        "records": Replay.model_validate(
                            {**replay.model_dump(), "records": records}
                        ).records
                    }
                ),
            )


def test_replay_rejects_nonfinite_scores(dataset):
    with pytest.raises(ValidationError):
        Replay(
            schema_version=1,
            dataset_id=dataset.dataset_id,
            model="test-only",
            prompt_version="test",
            records=[
                {
                    "profile_id": dataset.profiles[0].id,
                    "event_id": 1,
                    "score": float("nan"),
                    "confidence": 1,
                }
            ],
        )


def test_cli_prints_metrics_and_only_writes_report_when_requested(
    monkeypatch, tmp_path, capsys
):
    monkeypatch.setattr(sys, "argv", ["benchmark"])
    main()
    assert "NDCG@5" in capsys.readouterr().out
    output = tmp_path / "report.json"
    monkeypatch.setattr(sys, "argv", ["benchmark", "--output", str(output)])
    main()
    assert len(json.loads(output.read_text())["runs"]) == 15
    assert "No database or AI calls were made." in capsys.readouterr().out


def test_budget_only_changes_price_feature_without_other_experimental_features(dataset):
    profile = dataset.profiles[0]
    before = feature_rows(dataset, profile, False)
    after = feature_rows(dataset, profile, False, personalised_budget=True)
    for baseline, budget in zip(before, after, strict=True):
        assert baseline["excluded"] == budget["excluded"]
        for name in ("interest", "recency", "trending", "popularity", "schedule"):
            assert baseline["features"][name] == budget["features"][name]
            assert baseline["contributions"][name] == budget["contributions"][name]
    profile.budget_max = None
    assert all(
        row["features"]["price"] == 0.5
        for row in feature_rows(dataset, profile, False, personalised_budget=True)
    )
