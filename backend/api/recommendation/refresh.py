"""Transactional refresh queue; one leased generation per account across workers."""

import asyncio
import logging
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, func, literal, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.recommendation_refresh import RecommendationRefresh

SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]

logger = logging.getLogger(__name__)
LEASE_SECONDS = 120
COALESCE_SECONDS = 1
SUPERSEDED = "superseded"
FAILURE_MESSAGE = "Unable to update recommendations. Please retry."


async def lock_inputs(db: AsyncSession, user_id: UUID) -> None:
    """Serialize preference/schedule snapshots, including initially missing rows."""
    await db.execute(
        select(
            func.pg_advisory_xact_lock(
                literal(user_id.int % (1 << 63), type_=BigInteger)
            )
        )
    )


async def enqueue(db: AsyncSession, user_id: UUID) -> None:
    """Queue in the caller's settings transaction; never commit independently."""
    await db.execute(
        insert(RecommendationRefresh)
        .values(
            user_id=user_id,
            requested_version=1,
            completed_version=0,
            requested_at=func.now(),
        )
        .on_conflict_do_update(
            index_elements=[RecommendationRefresh.user_id],
            set_={
                "requested_version": RecommendationRefresh.requested_version + 1,
                "requested_at": func.now(),
                "error": None,
            },
        )
    )


def describe(row: RecommendationRefresh | None) -> dict:
    if row is None:
        return {
            "status": "idle",
            "requested_version": 0,
            "completed_version": 0,
            "error": None,
        }
    pending = row.requested_version > row.completed_version
    return {
        "status": "updating" if pending else "failed" if row.error else "idle",
        "requested_version": row.requested_version,
        "completed_version": row.completed_version,
        "error": row.error if not pending else None,
    }


def aware(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


@dataclass(frozen=True)
class Claim:
    user_id: UUID
    version: int
    token: UUID


async def claim_next(db: AsyncSession) -> Claim | None:
    now = datetime.now(UTC)
    row = (
        await db.execute(
            select(RecommendationRefresh)
            .where(
                RecommendationRefresh.requested_version
                > RecommendationRefresh.completed_version,
                RecommendationRefresh.requested_at
                <= now - timedelta(seconds=COALESCE_SECONDS),
                or_(
                    RecommendationRefresh.lease_expires_at.is_(None),
                    RecommendationRefresh.lease_expires_at <= now,
                ),
            )
            .order_by(RecommendationRefresh.requested_at, RecommendationRefresh.user_id)
            .with_for_update(skip_locked=True)
            .limit(1)
        )
    ).scalar_one_or_none()
    if row is None:
        return None
    claim = Claim(row.user_id, row.requested_version, uuid4())
    row.claimed_version, row.claim_token = claim.version, claim.token
    row.lease_expires_at = now + timedelta(seconds=LEASE_SECONDS)
    await db.commit()
    return claim


async def finish(db: AsyncSession, claim: Claim, error: str | None) -> None:
    row = (
        await db.execute(
            select(RecommendationRefresh)
            .where(
                RecommendationRefresh.user_id == claim.user_id,
                RecommendationRefresh.claim_token == claim.token,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        return  # A recovered worker owns the claim now, or the account was deleted.
    # An expired claim that did not write must be recovered, not reported done.
    if error != SUPERSEDED or row.requested_version > claim.version:
        row.completed_version = max(row.completed_version, claim.version)
        row.completed_at = datetime.now(UTC)
    row.error = (
        error
        if error != SUPERSEDED and row.requested_version == claim.version
        else None
    )
    row.claimed_version = row.claim_token = row.lease_expires_at = None
    await db.commit()


def generate(claim: Claim) -> str | None:
    # Lazy import: saving settings/status never needs the synchronous DB driver or SDK.
    from .diagnostics import new_report
    from .recommendation import insert_recommendations_for_user

    report = new_report()
    insert_recommendations_for_user(
        claim.user_id, diagnostics=report, refresh_claim=claim
    )
    if report.get("status") == "superseded":
        return SUPERSEDED
    if (
        report.get("status") == "preserved_scoring_failure"
        or report.get("fallback_reason") == "scoring_failure"
    ):
        return FAILURE_MESSAGE
    return None


async def heartbeat(factory: SessionFactory, claim: Claim) -> None:
    while True:
        await asyncio.sleep(LEASE_SECONDS / 3)
        async with factory() as db:
            await db.execute(
                update(RecommendationRefresh)
                .where(
                    RecommendationRefresh.user_id == claim.user_id,
                    RecommendationRefresh.claim_token == claim.token,
                )
                .values(
                    lease_expires_at=datetime.now(UTC)
                    + timedelta(seconds=LEASE_SECONDS)
                )
            )
            await db.commit()


async def run_claim(factory: SessionFactory, claim: Claim) -> None:
    pulse = asyncio.create_task(heartbeat(factory, claim))
    try:
        try:
            error = await asyncio.to_thread(generate, claim)
        except Exception as exc:  # noqa: BLE001 -- isolate job/worker failures
            logger.warning("Recommendation refresh failed (%s)", type(exc).__name__)
            error = FAILURE_MESSAGE
        async with factory() as db:
            await finish(db, claim, error)
    except asyncio.CancelledError:
        pulse.cancel()
        await asyncio.gather(pulse, return_exceptions=True)
        # A cancelled thread may still finish a request; expire its claim so its
        # guarded write is rejected and another worker can recover the job.
        async with factory() as db:
            await db.execute(
                update(RecommendationRefresh)
                .where(
                    RecommendationRefresh.user_id == claim.user_id,
                    RecommendationRefresh.claim_token == claim.token,
                )
                .values(lease_expires_at=datetime.now(UTC))
            )
            await db.commit()
        raise
    finally:
        pulse.cancel()
        await asyncio.gather(pulse, return_exceptions=True)


async def worker(factory: SessionFactory) -> None:
    """Poll persistent jobs. Failed generations require explicit retry, not paid loops."""
    while True:
        try:
            async with factory() as db:
                claim = await claim_next(db)
            if claim:
                await run_claim(factory, claim)
            else:
                await asyncio.sleep(1)
        except Exception as exc:  # noqa: BLE001 -- isolate job/worker failures
            logger.warning(
                "Recommendation refresh worker unavailable (%s)", type(exc).__name__
            )
            await asyncio.sleep(5)
