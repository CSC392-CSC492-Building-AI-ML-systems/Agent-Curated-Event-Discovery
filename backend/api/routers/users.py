import logging
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from starlette.concurrency import run_in_threadpool
from sqlalchemy import Date, case, cast, func, delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ..db.database import get_db
from ..models.event import Event, Tag, Venue

from ..models.preferences import UserPreferences, UserPreferenceTag
from ..models.user_actions import EventSaved
from ..models.recommendations import RecommendationRefresh, UserRecommendedEvent
from ..schemas.preferences import PreferencesResponse, PreferencesUpdate
from ..schemas.user_actions import SaveUpdate, SaveResponse
from ..utils.auth import get_current_user
from ..utils.constructors import build_event
from ..recommendation.recommendation import assess_refresh_threshold, insert_recommendations_for_user, insert_recommendations_for_user_helper, RefreshSuperseded

router = APIRouter(prefix="/users", tags=["Users"])
logger = logging.getLogger(__name__)

@router.get("/me")
def get_active_user(user: dict = Depends(get_current_user)):
    return {"id": user["sub"]}


# USER PREFERENCES
@router.put("/me/create", response_model=PreferencesResponse)
async def put_create(
    user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    # creates the user's preferences row in table to track onboarding status
    user_id = UUID(user["sub"])
    await db.execute(insert(UserPreferences).values(user_id=user_id, onboarding_completed=False))
    await db.commit()
    return { id: user_id }

@router.get("/me/preferences", response_model=PreferencesResponse)
async def get_preferences(
    user: dict = Depends(get_current_user), db: AsyncSession = Depends(get_db),
):
    # One query reads the profile and its tags from the same database snapshot.
    result = await db.execute(
        select(UserPreferences, UserPreferenceTag.tag_id)
        .outerjoin(UserPreferenceTag, UserPreferenceTag.user_id == UserPreferences.user_id)
        .where(UserPreferences.user_id == UUID(user["sub"]))
        .order_by(UserPreferenceTag.tag_id)
    )
    rows = result.all()
    if not rows:
        return PreferencesResponse()
    preferences = rows[0][0]
    return PreferencesResponse(
        age_group=preferences.age_group,
        budget=preferences.budget,
        interest_tag_ids=[tag_id for _, tag_id in rows if tag_id is not None],
        onboarding_completed=preferences.onboarding_completed,
    )

@router.put("/me/preferences", response_model=PreferencesResponse)
async def put_preferences(
    payload: PreferencesUpdate,
    user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    user_id = UUID(user["sub"])
    recommended_events = []
    try:
        result = await db.execute(select(Tag.id).where(Tag.id.in_(payload.interest_tag_ids)))
        unknown = sorted(set(payload.interest_tag_ids) - set(result.scalars().all()))
        if unknown:
            raise HTTPException(status_code=422, detail=f"Unknown interest tag IDs: {unknown}")
        result = await db.execute(select(UserPreferences.onboarding_completed).where(UserPreferences.user_id == user_id))
        onboarding_completed = result.scalar_one_or_none()
        values = {
            "age_group": payload.age_group,
            "budget": payload.budget,
            "onboarding_completed": True,
        }
        # The upsert locks this user's row until commit, serializing concurrent PUTs.
        await db.execute(
            insert(UserPreferences).values(user_id=user_id, **values)
            .on_conflict_do_update(index_elements=[UserPreferences.user_id], set_=values)
        )
        await db.execute(delete(UserPreferenceTag).where(UserPreferenceTag.user_id == user_id))
        await db.execute(insert(UserPreferenceTag).values([
            {"user_id": user_id, "tag_id": tag_id} for tag_id in payload.interest_tag_ids
        ]))
        await db.commit()
        if not onboarding_completed: # this is the first time user saved preferences, refresh requests
            await insert_recommendations_for_user_helper(user_id=str(user_id), db=db)
            rec_events = await db.execute(
                select(Event, func.ST_AsGeoJSON(Venue.coordinates).label("coordinates_geojson"), UserRecommendedEvent.description, UserRecommendedEvent.reason, UserRecommendedEvent.reason_detail)
                .join(Event.venue_obj)
                .join(UserRecommendedEvent, UserRecommendedEvent.event_id == Event.id)
                .options(selectinload(Event.tags), selectinload(Event.organizer_obj), selectinload(Event.venue_obj))
                .where(UserRecommendedEvent.user_id == UUID(user["sub"]), UserRecommendedEvent.rejected.is_(False))
                .order_by(UserRecommendedEvent.rank_position.asc().nulls_last(), Event.id)
            )
            rec_events = rec_events.all()
            for event, coordinates_geojson, description, reason, reason_detail in rec_events:
                temp = build_event(event, coordinates_geojson)
                temp["recommendation"] = description
                temp["reason"] = reason
                temp["reason_detail"] = reason_detail
                recommended_events.append(temp)
    
    except HTTPException:
        await db.rollback()
        raise
    except IntegrityError:
        await db.rollback()
        # A tag can be removed between validation and insertion; the FK rejects it.
        raise HTTPException(status_code=422, detail="Preferences could not be saved; refresh tags and retry") from None
    except SQLAlchemyError:
        await db.rollback()
        logger.error("Saving user preferences failed")
        raise HTTPException(status_code=500, detail="Unable to save preferences; please retry") from None

    return PreferencesResponse(**payload.model_dump(), onboarding_completed=True, recommended_events=recommended_events)

@router.get("/me/recommended-events")
async def get_recommended_events(
    user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # print(f"user: {user['sub']}")
    rec_events = await db.execute(
        select(Event, func.ST_AsGeoJSON(Venue.coordinates).label("coordinates_geojson"), UserRecommendedEvent.description, UserRecommendedEvent.reason, UserRecommendedEvent.reason_detail)
        .join(Event.venue_obj)
        .join(UserRecommendedEvent, UserRecommendedEvent.event_id == Event.id)
        .options(selectinload(Event.tags), selectinload(Event.organizer_obj), selectinload(Event.venue_obj))
        .where(UserRecommendedEvent.user_id == UUID(user["sub"]), UserRecommendedEvent.rejected.is_(False))
        .order_by(UserRecommendedEvent.rank_position.asc().nulls_last(), Event.id)
    )
    rec_events = rec_events.all()
    if not rec_events or len(rec_events) == 0:
        await insert_recommendations_for_user_helper(user_id=str(user["sub"]), db=db)
    else:
        # print(f"rec_events: {rec_events}")
        pass
    recommended_events = []
    for event, coordinates_geojson, description, reason, reason_detail in rec_events:
        temp = build_event(event, coordinates_geojson)
        temp["recommendation"] = description
        temp["reason"] = reason
        temp["reason_detail"] = reason_detail
        recommended_events.append(temp)

    return recommended_events


@router.get("/me/recommended-events/refresh")
async def get_refresh_times(
    response: Response, user: dict = Depends(get_current_user), db: AsyncSession = Depends(get_db),
) -> dict[str, datetime | None]:
    response.headers["Cache-Control"] = "private, no-store"
    row = await db.get(RecommendationRefresh, UUID(user["sub"]))
    return {"requested_at": row.requested_at if row else None, "completed_at": row.completed_at if row else None}


@router.post("/me/recommended-events/refresh", status_code=204, response_class=Response)
async def refresh_recommendations(
    user: dict = Depends(get_current_user), db: AsyncSession = Depends(get_db),
):

    requested = insert(RecommendationRefresh).values(user_id=UUID(user["sub"]), requested_at=func.clock_timestamp(), request_version=1)
    today_utc = cast(func.timezone('UTC', func.now()), Date)
    prev_requested_at = cast(func.timezone('UTC', RecommendationRefresh.requested_at), Date) 
    requested_at = await db.scalar(requested.on_conflict_do_update(
        index_elements=[RecommendationRefresh.user_id], set_={"requested_at": func.clock_timestamp(), "requested_version": case(prev_requested_at < today_utc, 1, else_=RecommendationRefresh.requested_version + 1)}
    ).returning(RecommendationRefresh.requested_at))
    
    await db.commit()
    try:
        await run_in_threadpool(insert_recommendations_for_user, user_id=user["sub"], requested_at=requested_at)
    except RefreshSuperseded:
        raise HTTPException(status_code=409, detail="A newer refresh was requested") from None
    except Exception:
        logger.exception("Recommendation refresh failed")
        raise HTTPException(status_code=500, detail="Unable to refresh recommendations; please retry") from None
    return Response(status_code=204)


@router.put("/me/recommended-events/{event_id}/rejected")
async def reject_recommended_event(
    event_id: int,
    user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        result = await db.execute(
            update(UserRecommendedEvent)
            .where(UserRecommendedEvent.user_id == UUID(user["sub"]), UserRecommendedEvent.event_id == event_id)
            .values(rejected=True)
        )

        if result.rowcount == 0:  # Only an event recommended to the user can be rejected
            raise HTTPException(status_code=404, detail="Event was not recommended to this user")
        await db.commit()
    except HTTPException:
        await db.rollback()
        raise
    except SQLAlchemyError:
        await db.rollback()
        logger.error("Recommended event rejection failed")
        raise HTTPException(status_code=500, detail="Unable to reject event; please retry") from None

    return {"event_id": event_id, "rejected": True}


# USER SAVES
@router.get("/me/saves")
async def get_saves(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Event,
            func.ST_AsGeoJSON(Venue.coordinates).label("coordinates_geojson"))
        .select_from(EventSaved)
        .join(EventSaved.event_obj)
        .join(Event.venue_obj)
        .options(selectinload(Event.tags), selectinload(Event.organizer_obj), selectinload(Event.venue_obj))
        .where(EventSaved.user_id == UUID(user["sub"]))
        .order_by(EventSaved.timestamp.desc(), Event.id)
        .offset(skip)
        .limit(limit)
    )

    rows = result.all()
    return [
            build_event(event, coordinates_geojson)
            for event, coordinates_geojson in rows
        ]

@router.put("/me/save", response_model=SaveResponse)
async def put_save(
    payload: SaveUpdate,
    user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        db.add(EventSaved(user_id=UUID(user["sub"]), event_id=payload.id, timestamp=func.now()))
        await db.flush() #raise integrity error if alr saved
        await db.execute(
            update(Event)
            .where(Event.id == payload.id)
            .values(saves=Event.saves + 1)
        )
        await db.commit()
    except HTTPException:
        print(f"HTTPException error: {e.orig}") 
        await db.rollback()
        raise
    except IntegrityError as e:
        await db.rollback()
        print(f"Integrity error: {e.orig}") 
        raise HTTPException(status_code=422, detail="Error saving event, please reload")
    except SQLAlchemyError as e:
        print(f"SQLAlchemy error: {e}")
        await db.rollback()
        raise HTTPException(status_code=500, detail="Unable to save event; please retry") from None
    # check if we need to refresh recommendations
    refresh = await run_in_threadpool(assess_refresh_threshold, user["sub"])
    if refresh:       
        await insert_recommendations_for_user_helper(user_id=str(user["sub"]), db=db)
    return SaveResponse(message="Successfully saved", id=payload.id)

@router.delete("/me/save", response_model=SaveResponse)
async def delete_save(
    payload: SaveUpdate,
    user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        res = await db.execute(
            delete(EventSaved).where(
                EventSaved.user_id == UUID(user["sub"]),
                EventSaved.event_id == payload.id,
            )
        )
        if res.rowcount:
            await db.execute(
                update(Event)
                .where(Event.id == payload.id)
                .values(saves=Event.saves - 1)
            )
        await db.commit()
    except HTTPException:
        await db.rollback()
        raise
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=422, detail="Error unsaving event, please reload")
    except SQLAlchemyError:
        await db.rollback()
        raise HTTPException(status_code=500, detail="Unable to unsave event; please retry") from None

    return SaveResponse(message="Successfully unsaved", id=payload.id)
