from uuid import UUID

from sqlalchemy import ForeignKey, Uuid, Integer, Text, DateTime, Float
from sqlalchemy.orm import Mapped, mapped_column
from datetime import datetime
from .base import Base


class EventClicked(Base):
    __tablename__ = "event_clicked"
    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("auth.users.id", ondelete="CASCADE"), primary_key=True
    )
    event_id: Mapped[int] = mapped_column(
        ForeignKey("event.id", ondelete="CASCADE"), primary_key=True
    )
    num_clicks: Mapped[int] = mapped_column(Integer, nullable=False)
    last_clicked: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class TagClicked(Base):
    __tablename__ = "tag_clicked"
    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("auth.users.id", ondelete="CASCADE"), primary_key=True
    )
    tag_id: Mapped[int] = mapped_column(
        ForeignKey("tag.id", ondelete="CASCADE"), primary_key=True
    )
    num_clicks: Mapped[int] = mapped_column(Integer, nullable=False)
    last_clicked: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class SearchPerformed(Base):
    __tablename__ = "search_performed"
    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("auth.users.id", ondelete="CASCADE"), primary_key=True
    )
    query: Mapped[str] = mapped_column(Text, primary_key=True)
    num_searches: Mapped[int] = mapped_column(Integer, nullable=False)
    last_searched: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

class EventTrending(Base):
    __tablename__ = "event_trending"
    event_id: Mapped[int] = mapped_column(ForeignKey("event.id", ondelete="CASCADE"), primary_key=True)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

class EventPopular(Base):
    __tablename__ = "event_popular"
    event_id: Mapped[int] = mapped_column(ForeignKey("event.id", ondelete="CASCADE"), primary_key=True)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
