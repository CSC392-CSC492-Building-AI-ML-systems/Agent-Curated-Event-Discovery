"""Read refresh status and retry failures without generating on ordinary reads."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.database import get_db
from ..models.recommendation_refresh import RecommendationRefresh
from ..recommendation.refresh import describe, enqueue
from ..utils.auth import get_current_user

router = APIRouter(prefix="/users/me/recommendation-refresh", tags=["Recommendations"])


class RefreshStatus(BaseModel):
    status: Literal["idle", "updating", "failed"]
    requested_version: int
    completed_version: int
    error: str | None


@router.get("", response_model=RefreshStatus)
async def status(
    response: Response,
    user: Annotated[dict, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    response.headers["Cache-Control"] = "private, no-store"
    row = (
        await db.execute(
            select(RecommendationRefresh).where(
                RecommendationRefresh.user_id == UUID(user["sub"])
            )
        )
    ).scalar_one_or_none()
    return describe(row)


@router.post("", response_model=RefreshStatus)
async def retry(
    response: Response,
    user: Annotated[dict, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    response.headers["Cache-Control"] = "private, no-store"
    row = (
        await db.execute(
            select(RecommendationRefresh)
            .where(RecommendationRefresh.user_id == UUID(user["sub"]))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is not None and row.error and row.requested_version == row.completed_version:
        await enqueue(db, UUID(user["sub"]))
        await db.commit()
        await db.refresh(row)
    return describe(row)
