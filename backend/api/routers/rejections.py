"""Authenticated, reversible recommendation feedback. No preference inference."""

import logging
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.database import get_db
from ..models.recommendations import UserRecommendedEvent
from ..models.rejections import EventRejection
from ..schemas.rejections import RejectionResponse, RejectionUpdate
from ..utils.auth import get_current_user

router = APIRouter(
    prefix="/users/me/recommended-events", tags=["Recommendation feedback"]
)
logger = logging.getLogger(__name__)


async def feedback_records(db: AsyncSession, user_id: UUID, event_id: int):
    """Lock the recommendation before its feedback, consistently across mutations."""
    recommendation = (
        await db.execute(
            select(UserRecommendedEvent)
            .where(
                UserRecommendedEvent.user_id == user_id,
                UserRecommendedEvent.event_id == event_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    feedback = (
        await db.execute(
            select(EventRejection)
            .where(
                EventRejection.user_id == user_id, EventRejection.event_id == event_id
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if recommendation is None and feedback is None:
        raise HTTPException(
            status_code=404, detail="Event was not recommended to this user"
        )
    return recommendation, feedback


@router.put("/{event_id}/rejected", response_model=RejectionResponse)
async def reject_event(
    event_id: int,
    user: Annotated[dict, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    payload: RejectionUpdate | None = None,
):
    try:
        owner = UUID(user["sub"])
        recommendation, feedback = await feedback_records(db, owner, event_id)
        if feedback is None:
            feedback = EventRejection(user_id=owner, event_id=event_id)
            db.add(feedback)
        if payload is not None and "reason" in payload.model_fields_set:
            feedback.reason = payload.reason
        feedback.updated_at = datetime.now(UTC)
        if recommendation is not None:
            recommendation.rejected = (
                True  # Compatibility with older generators/readers.
            )
        reason = feedback.reason
        await db.commit()
        return RejectionResponse(event_id=event_id, rejected=True, reason=reason)
    except HTTPException:
        await db.rollback()
        raise
    except SQLAlchemyError:
        await db.rollback()
        logger.error("Recommendation rejection failed")
        raise HTTPException(
            status_code=500, detail="Unable to remove recommendation; please retry"
        ) from None


@router.delete("/{event_id}/rejected", response_model=RejectionResponse)
async def undo_rejection(
    event_id: int,
    user: Annotated[dict, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    try:
        recommendation, feedback = await feedback_records(
            db, UUID(user["sub"]), event_id
        )
        if feedback is not None:
            await db.delete(feedback)
        if recommendation is not None:
            recommendation.rejected = False
        await db.commit()
        return RejectionResponse(event_id=event_id, rejected=False, reason=None)
    except HTTPException:
        await db.rollback()
        raise
    except SQLAlchemyError:
        await db.rollback()
        logger.error("Undo recommendation rejection failed")
        raise HTTPException(
            status_code=500, detail="Unable to restore recommendation; please retry"
        ) from None
