"""Persistent content judgments; never cache eligibility or final recommendation order."""

import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ..models.recommendation_score import RecommendationScore
from .ranking import judgment_status

CACHE_TTL = timedelta(hours=24)


def fingerprint(state: dict, question: dict, model: str, prompt_version: str) -> str:
    """Hash exactly the model-visible content and rubric, without retaining it."""
    payload = json.dumps(
        {
            "state": state,
            "question": question,
            "model": model,
            "prompt_version": prompt_version,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def load_scores(
    factory: Callable[[], Session], user_id: UUID, keys: dict[int, str]
) -> dict[int, tuple[float, float]]:
    """Fetch matching, unexpired judgments for only this account and candidate set."""
    now = datetime.now(UTC)
    with factory() as session:
        rows = session.scalars(
            select(RecommendationScore).where(
                RecommendationScore.user_id == user_id,
                RecommendationScore.event_id.in_(keys),
                RecommendationScore.created_at > now - CACHE_TTL,
                RecommendationScore.created_at <= now,
            )
        ).all()
        result = {}
        for row in rows:
            if keys[row.event_id] != row.input_hash:
                continue
            try:
                judgment_status(row.score, row.confidence)
            except ValueError:
                continue
            result[row.event_id] = (row.score, row.confidence)
        return result


def store_scores(
    factory: Callable[[], Session],
    user_id: UUID,
    keys: dict[int, str],
    judgments: dict[int, tuple[float, float]],
) -> None:
    """Replace only newly scored entries after every requested judgment validates."""
    if not judgments:
        return
    with factory() as session:
        now = datetime.now(UTC)
        for event_id, (score, confidence) in judgments.items():
            judgment_status(score, confidence)
            statement = insert(RecommendationScore).values(
                user_id=user_id,
                event_id=event_id,
                input_hash=keys[event_id],
                score=score,
                confidence=confidence,
                created_at=now,
            )
            session.execute(
                statement.on_conflict_do_update(
                    index_elements=[
                        RecommendationScore.user_id,
                        RecommendationScore.event_id,
                    ],
                    set_={
                        "input_hash": statement.excluded.input_hash,
                        "score": statement.excluded.score,
                        "confidence": statement.excluded.confidence,
                        "created_at": statement.excluded.created_at,
                    },
                )
            )
        session.commit()
