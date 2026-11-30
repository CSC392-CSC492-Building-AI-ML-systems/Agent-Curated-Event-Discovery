"""Event readers must work with the current schema, without the old source-ID column."""

import os
from datetime import date
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Text, create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

with patch.dict(
    os.environ, {"DATABASE_URL": "postgresql+asyncpg://test:test@localhost/test"}
):
    from api.db.database import get_db
    from api.models.calendar import CalendarEvent
    from api.models.event import Base, Event, Organizer, Tag, Venue, event_tags
    from api.models.user_actions import EventSaved
    from api.routers import calendar, events, users
    from api.utils.auth import get_current_user


@pytest.fixture
def current_schema_client():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )

    @event.listens_for(engine, "connect")
    def configure(connection, _):
        for name in ("ST_AsGeoJSON", "ST_AsBinary", "ST_GeogFromText"):
            connection.create_function(name, 1, lambda value: value)
        for name in ("AsGeoJSON", "AsBinary"):
            connection.create_function(name, -1, lambda value, *args: value)

    # Define the actual event columns independently of the ORM so a stale mapping
    # reproduces UndefinedColumn instead of silently creating its own missing field.
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE event (id INTEGER PRIMARY KEY, name TEXT NOT NULL, "
            "description TEXT NOT NULL, startdate DATE NOT NULL, enddate DATE NOT NULL, "
            "starttime TIME, endtime TIME, venue INTEGER NOT NULL, organizer INTEGER, "
            "price NUMERIC, link TEXT NOT NULL, eighteenplus BOOLEAN NOT NULL, "
            "clicks INTEGER DEFAULT 0, saves INTEGER DEFAULT 0, likes INTEGER DEFAULT 0)"
        )
    coordinates = Venue.__table__.c.coordinates
    original = coordinates.type
    coordinates.type = Text()
    try:
        Base.metadata.create_all(
            engine,
            tables=[
                Venue.__table__,
                Organizer.__table__,
                Tag.__table__,
                event_tags,
                CalendarEvent.__table__,
                EventSaved.__table__,
            ],
        )
    finally:
        coordinates.type = original
    owner = uuid4()
    with Session(engine) as db:
        venue = Venue(id=1, name="Gallery", address="Toronto")
        db.add(
            Event(
                id=1,
                name="Exhibition",
                description="Art exhibition",
                venue_obj=venue,
                startdate=date(2026, 12, 1),
                enddate=date(2026, 12, 1),
                link="https://example.com/event",
                eighteenplus=False,
                saves=1,
            )
        )
        db.flush()
        db.add_all(
            [
                EventSaved(user_id=owner, event_id=1),
                CalendarEvent(user_id=owner, event_id=1),
            ]
        )
        db.commit()

    async def database():
        with Session(engine) as session:

            class Adapter:
                async def execute(self, statement):
                    return session.execute(statement)

            yield Adapter()

    app = FastAPI()
    for router in (events.router, users.router, calendar.router):
        app.include_router(router)
    app.dependency_overrides[get_db] = database
    app.dependency_overrides[get_current_user] = lambda: {"sub": str(owner)}
    try:
        with TestClient(app) as client:
            yield client
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    "path", ["/events?limit=1", "/events/1", "/users/me/saves", "/users/me/calendar"]
)
def test_event_readers_work_without_removed_source_column(current_schema_client, path):
    response = current_schema_client.get(path)
    assert response.status_code == 200
    payload = response.json()
    item = payload[0] if isinstance(payload, list) else payload
    assert item["id"] == 1
    assert item["name"] == "Exhibition"
    assert item["venue"]["name"] == "Gallery"
