"""Deterministic offline experiments. No database, environment secrets, or AI clients."""

import argparse
import json
import math
from datetime import date, datetime
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .budget import affordability
from .ranking import order_candidates

ROOT = Path(__file__).resolve().parents[3]
DATASET_PATH = ROOT / "benchmarks/recommendations/dataset.json"
FEATURES = ("interest", "recency", "trending", "popularity", "price", "schedule")
CURRENT_WEIGHTS = {
    "interest": 0.3,
    "recency": 0.3,
    "trending": 0.3,
    "popularity": 0,
    "price": 0.1,
    "schedule": 0,
}
FIT_WEIGHTS = {
    "interest": 0.45,
    "recency": 0.1,
    "trending": 0.1,
    "popularity": 0.05,
    "price": 0.15,
    "schedule": 0.15,
}


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Window(Record):
    day: int = Field(ge=0, le=6)
    start: int = Field(ge=0, lt=1440)
    end: int = Field(gt=0, le=1440)

    @model_validator(mode="after")
    def ordered(self):
        if self.end <= self.start:
            raise ValueError("Availability ranges must have positive duration")
        return self


class History(Record):
    event_id: int
    action: Literal["save", "click"]


class Profile(Record):
    id: str
    name: str
    split: Literal["tune", "heldout"]
    interests: list[str]
    budget_max: float | None = Field(ge=0)
    availability: list[Window]
    history: list[History]
    rejected_ids: list[int]
    calendar_ids: list[int]


class BenchmarkEvent(Record):
    id: int
    name: str
    description: str
    tags: list[str]
    date: date
    start_minute: int | None = Field(ge=0, lt=1440)
    duration_minutes: int | None = Field(gt=0, le=1440)
    price: float | None = Field(ge=0)
    venue: str
    popularity: float = Field(ge=0, le=1)
    trending: float = Field(ge=0, le=1)


class Label(Record):
    profile_id: str
    event_id: int
    relevance: int = Field(ge=0, le=3)
    rationale: str


class Dataset(Record):
    schema_version: Literal[1]
    dataset_id: str
    as_of: datetime
    timezone: Literal["America/Toronto"]
    label_status: str
    rubric: dict[str, str]
    profiles: list[Profile]
    events: list[BenchmarkEvent]
    labels: list[Label]

    @model_validator(mode="after")
    def validate_references(self):
        if self.as_of.utcoffset() is None:
            raise ValueError("as_of must include a timezone")
        profile_ids, event_ids = (
            {p.id for p in self.profiles},
            {e.id for e in self.events},
        )
        if (
            not profile_ids
            or not event_ids
            or len(profile_ids) != len(self.profiles)
            or len(event_ids) != len(self.events)
        ):
            raise ValueError(
                "Profiles and events must have unique IDs and cannot be empty"
            )
        pairs = [(label.profile_id, label.event_id) for label in self.labels]
        if len(set(pairs)) != len(pairs) or set(pairs) != {
            (p, e) for p in profile_ids for e in event_ids
        }:
            raise ValueError("Exactly one rating is required per profile/event pair")
        for profile in self.profiles:
            referenced = set(
                profile.rejected_ids
                + profile.calendar_ids
                + [h.event_id for h in profile.history]
            )
            if not referenced <= event_ids:
                raise ValueError("Profile history/exclusions reference unknown events")
            today = self.as_of.astimezone(ZoneInfo(self.timezone)).date()
            excluded_ids = set(profile.rejected_ids + profile.calendar_ids) | {
                event.id
                for event in self.events
                if not 0 <= (event.date - today).days < 30
            }
            if any(
                label.profile_id == profile.id
                and label.event_id in excluded_ids
                and label.relevance > 0
                for label in self.labels
            ):
                raise ValueError(
                    "Hard-excluded events must have zero recommendation relevance"
                )
        return self


class Judgment(Record):
    profile_id: str
    event_id: int
    score: float = Field(ge=0, le=4)
    confidence: float = Field(ge=0, le=1)


class Usage(Record):
    requests: int = Field(ge=0)
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    elapsed_ms: float = Field(ge=0)


class Replay(Record):
    schema_version: Literal[1]
    dataset_id: str
    model: str = Field(min_length=1)
    prompt_version: str = Field(min_length=1)
    records: list[Judgment]
    usage: Usage | None = None

    def validate_for(self, dataset: Dataset):
        pairs = [(r.profile_id, r.event_id) for r in self.records]
        allowed = {(p.id, e.id) for p in dataset.profiles for e in dataset.events}
        if (
            self.dataset_id != dataset.dataset_id
            or len(set(pairs)) != len(pairs)
            or not set(pairs) <= allowed
        ):
            raise ValueError(
                "Replay must match the dataset with unique, known profile/event pairs"
            )


def ranking_metrics(
    order: list[int], labels: dict[int, int], k: int
) -> dict[str, float]:
    """Missing recommendation slots count as misses; relevance >=2 is a positive."""
    if k < 1 or len(set(order)) != len(order) or not set(order) <= labels.keys():
        raise ValueError("Invalid ranking or cutoff")
    gains = [labels[event_id] for event_id in order[:k]]
    hits = sum(grade >= 2 for grade in gains)
    positives = sum(grade >= 2 for grade in labels.values())
    dcg = sum((2**grade - 1) / math.log2(i + 2) for i, grade in enumerate(gains))
    ideal = sum(
        (2**grade - 1) / math.log2(i + 2)
        for i, grade in enumerate(sorted(labels.values(), reverse=True)[:k])
    )
    return {
        "precision": hits / k,
        "recall": hits / positives if positives else 0,
        "ndcg": dcg / ideal if ideal else 0,
    }


def feature_rows(
    dataset: Dataset, profile: Profile, fit: bool, *, personalised_budget: bool = False
) -> list[dict]:
    """Offline candidate scoring; historical global scores are fixed fixture inputs.

    current_weights mirrors the low-history production formula, but uses frozen
    fixture scores and dates. fit_aware adds experimental schedule/budget features.
    This is not a claim of production SQL equivalence or measured model quality.
    """
    weights = FIT_WEIGHTS if fit else CURRENT_WEIGHTS
    today = dataset.as_of.astimezone(ZoneInfo(dataset.timezone)).date()
    events = {e.id: e for e in dataset.events}
    raw_tags = {tag: 2.0 for tag in profile.interests}
    for history in profile.history:
        for tag in events[history.event_id].tags:
            raw_tags[tag] = raw_tags.get(tag, 0) + (
                2 if history.action == "save" else 1
            )
    maximum = max(raw_tags.values(), default=0)
    tag_scores = {
        tag: math.log1p(value) / math.log1p(maximum) for tag, value in raw_tags.items()
    }
    result = []
    for event in dataset.events:
        days = (event.date - today).days
        excluded = (
            "Past event"
            if days < 0
            else "Outside 30-day window"
            if days >= 30
            else "Rejected"
            if event.id in profile.rejected_ids
            else "Already on calendar"
            if fit and event.id in profile.calendar_ids
            else None
        )
        matching = [tag for tag in event.tags if tag in tag_scores]
        interest = sum(tag_scores[tag] for tag in matching)
        budget_known = profile.budget_max is not None and event.price is not None
        price_fit = (
            0.5 if not budget_known else float(event.price <= profile.budget_max)
        )
        schedule_known = (
            bool(profile.availability)
            and event.start_minute is not None
            and event.duration_minutes is not None
        )
        schedule_fit = 0.5
        if schedule_known:
            day = (event.date.weekday() + 1) % 7
            schedule_fit = float(
                any(
                    w.day == day
                    and w.start <= event.start_minute
                    and event.start_minute + event.duration_minutes <= w.end
                    for w in profile.availability
                )
            )
        features = {
            "interest": interest,
            "recency": 0.5 ** (max(days, 0) / 7),
            "trending": event.trending,
            "popularity": event.popularity,
            "price": affordability(event.price, profile.budget_max)
            if personalised_budget
            else price_fit
            if fit
            else max(1 - (event.price if event.price is not None else 10) * 0.1, 0),
            "schedule": schedule_fit if fit else 0,
        }
        contributions = {key: features[key] * weights[key] for key in FEATURES}
        reasons = ["Matches " + ", ".join(matching)] if matching else []
        if (
            (fit or personalised_budget)
            and budget_known
            and event.price <= profile.budget_max
        ):
            reasons.append("Within stated budget")
        if fit and schedule_known and schedule_fit:
            reasons.append("Fits usual availability")
        result.append(
            {
                "event": event.model_dump(mode="json"),
                "excluded": excluded,
                "features": features,
                "contributions": contributions,
                "score": sum(contributions.values()),
                "reasons": reasons or ["Freshness and engagement signals"],
                "unknowns": (["Price unknown"] if event.price is None else [])
                + (["Time unknown"] if event.start_minute is None else []),
            }
        )
    return result


def build_report(dataset: Dataset, replay: Replay | None = None) -> dict:
    if replay:
        replay.validate_for(dataset)
    runs = []
    for profile in dataset.profiles:
        labels = {
            label.event_id: label
            for label in dataset.labels
            if label.profile_id == profile.id
        }
        for strategy in ("current_weights", "budget_only", "fit_aware"):
            rows = feature_rows(
                dataset,
                profile,
                fit=strategy == "fit_aware",
                personalised_budget=strategy == "budget_only",
            )
            order = [
                r["event"]["id"]
                for r in sorted(rows, key=lambda r: (-r["score"], r["event"]["id"]))
                if not r["excluded"]
            ]
            strategies = [(strategy, order)]
            judgments = (
                {
                    r.event_id: (r.score, r.confidence)
                    for r in replay.records
                    if r.profile_id == profile.id
                }
                if replay
                else {}
            )
            if strategy == "current_weights" and replay:
                strategies.append(
                    (
                        "jev_replay",
                        order_candidates(order, judgments, len(order)) if order else [],
                    )
                )
            for name, ranked in strategies:
                positions = {event_id: i + 1 for i, event_id in enumerate(ranked)}
                runs.append(
                    {
                        "profile_id": profile.id,
                        "strategy": name,
                        "order": ranked,
                        "metrics": {
                            str(k): ranking_metrics(
                                ranked,
                                {i: label.relevance for i, label in labels.items()},
                                k,
                            )
                            for k in (5, 10)
                        },
                        "replay_coverage": sum(i in judgments for i in order)
                        if name == "jev_replay"
                        else None,
                        "rows": [
                            {
                                **row,
                                "rank": positions.get(row["event"]["id"]),
                                "label": labels[row["event"]["id"]].model_dump(),
                                "judgment": {
                                    "score": judgments[row["event"]["id"]][0],
                                    "confidence": judgments[row["event"]["id"]][1],
                                }
                                if name == "jev_replay"
                                and row["event"]["id"] in judgments
                                else None,
                                "ranking_status": row["excluded"]
                                or (
                                    "Ranked"
                                    if row["event"]["id"] in positions
                                    else "Confident low match"
                                ),
                            }
                            for row in rows
                        ],
                    }
                )
    return {
        "schema_version": 1,
        "dataset_id": dataset.dataset_id,
        "as_of": dataset.as_of.isoformat(),
        "label_status": dataset.label_status,
        "profiles": [p.model_dump() for p in dataset.profiles],
        "features": list(FEATURES),
        "weights": {
            "current_weights": CURRENT_WEIGHTS,
            "budget_only": CURRENT_WEIGHTS,
            "fit_aware": FIT_WEIGHTS,
        },
        "replay": replay.model_dump() if replay else None,
        "runs": runs,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DATASET_PATH)
    parser.add_argument(
        "--replay", type=Path, help="Recorded Jev scores; no requests are made"
    )
    parser.add_argument(
        "--output", type=Path, help="Optional JSON report; otherwise print metrics only"
    )
    args = parser.parse_args()
    dataset = Dataset.model_validate_json(args.dataset.read_text())
    replay = (
        Replay.model_validate_json(args.replay.read_text()) if args.replay else None
    )
    report = build_report(dataset, replay)
    print(dataset.label_status)
    print(f"{'Profile':<20} {'Strategy':<17} {'P@5':>7} {'R@5':>7} {'NDCG@5':>8}")
    for run in report["runs"]:
        metrics = run["metrics"]["5"]
        print(
            f"{run['profile_id']:<20} {run['strategy']:<17} {metrics['precision']:7.1%} {metrics['recall']:7.1%} {metrics['ndcg']:8.1%}"
        )
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n")
        print(f"Wrote {len(report['runs'])} offline runs to {args.output}.")
    print("No database or AI calls were made.")


if __name__ == "__main__":
    main()
