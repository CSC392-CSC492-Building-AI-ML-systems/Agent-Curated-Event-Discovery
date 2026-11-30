"""Durable per-account refresh requests and expiring worker claims."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import BigInteger, DateTime, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class RecommendationRefresh(Base):
    __tablename__ = "recommendation_refresh"
    user_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    requested_version: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=1
    )
    completed_version: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0
    )
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    claimed_version: Mapped[int | None] = mapped_column(BigInteger)
    claim_token: Mapped[UUID | None] = mapped_column(Uuid)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(String(200))
