from fastapi import APIRouter, Request, HTTPException, Response
from ..ingestion_and_scraping.ingest import ingest
from ..ingestion_and_scraping.scrape import scrape
from ..recommendation.recommendation import update_trends
import os
import secrets

router = APIRouter(prefix="/cron", tags=["Cron"])

@router.get("/events")
async def update_events(request: Request):
    auth_header = request.headers.get("authorization")
    cron_secret = os.getenv("CRON_SECRET")
    if not cron_secret or not secrets.compare_digest(auth_header or "",f"Bearer {cron_secret}"):
        raise HTTPException(status_code=401, detail="Unauthorized")

    ingest()
    if scrape() != -1:
        return Response(status_code=200)
    return Response(status_code=500)

@router.get("/trending")
async def update_trending(request: Request):
    auth_header = request.headers.get("authorization")
    cron_secret = os.getenv("CRON_SECRET")
    if not cron_secret or not secrets.compare_digest(auth_header or "",f"Bearer {cron_secret}"):
        raise HTTPException(status_code=401, detail="Unauthorized")
    try:
        update_trends()
        return Response(status_code=200)
    except Exception:
        return Response(status_code=500)