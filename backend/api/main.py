import asyncio
import os
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .db.database import SessionLocal
from .recommendation.refresh import worker
from .routers import (
    account,
    analytics,
    availability,
    calendar,
    calendar_subscriptions,
    events,
    friendships,
    profile,
    recommendation_refresh,
    rejections,
    tags,
    users,
)
from .utils.calendar_logging import install_calendar_log_filter


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(worker(SessionLocal))
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(lifespan=lifespan)
install_calendar_log_filter()

# Comma-separated origins can override the default local Vite addresses.
origins = [
    origin.strip()
    for origin in os.getenv(
        "FRONTEND_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
    ).split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_methods=["GET", "PUT", "POST", "DELETE"],
    allow_headers=["Accept", "Authorization", "Content-Type"],
)

app.include_router(events.router)
app.include_router(tags.router)
app.include_router(users.router)
app.include_router(calendar.router)
app.include_router(calendar_subscriptions.router)
app.include_router(availability.router)
app.include_router(analytics.router)
app.include_router(profile.router)
app.include_router(account.router)
app.include_router(friendships.router)
app.include_router(rejections.router)
app.include_router(recommendation_refresh.router)


@app.get("/")
async def root():
    return {"message": "it's working"}
