from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..models import Trip, TrekDestination
from ..services.ics import build_ics
from ..services.itinerary import trip_dict
from ..services.pricing import CURRENCIES

router = APIRouter(prefix="/api", tags=["public"])


@router.get("/health")
async def health():
    from ..services.locks import get_lock_manager

    return {"status": "ok", "lock_backend": get_lock_manager().backend}


@router.get("/currencies")
async def currencies():
    return {code: float(rate) for code, rate in CURRENCIES.items()}


async def _shared_trip(db: AsyncSession, token: str) -> Trip:
    trip = await db.scalar(select(Trip).where(Trip.share_token == token))
    if trip is None or not trip.is_shared:
        raise HTTPException(404, "This shared trip does not exist or sharing was disabled")
    return trip


@router.get("/public/trips/{token}")
async def public_trip(token: str, db: AsyncSession = Depends(get_db)):
    return trip_dict(await _shared_trip(db, token), public=True)


@router.get("/public/trips/{token}/calendar.ics")
async def public_trip_ics(token: str, db: AsyncSession = Depends(get_db)):
    trip = await _shared_trip(db, token)
    return Response(
        build_ics(trip, public=True),
        media_type="text/calendar",
        headers={"Content-Disposition": 'attachment; filename="shared-trip.ics"'},
    )


@router.get("/destinations")
async def destinations(category: str | None = None, db: AsyncSession = Depends(get_db)):
    stmt = select(TrekDestination).order_by(TrekDestination.from_price_usd)
    if category:
        stmt = stmt.where(TrekDestination.category == category)
    return [
        {
            "id": t.id,
            "slug": t.slug,
            "name": t.name,
            "region": t.region,
            "category": t.category,
            "duration_days": t.duration_days,
            "difficulty": t.difficulty,
            "max_altitude_m": t.max_altitude_m,
            "from_price_usd": float(t.from_price_usd),
            "gateway_airport": t.gateway_airport,
            "hotel_city": t.hotel_city,
            "best_season": t.best_season,
            "summary": t.summary,
            "highlights": t.highlights_json,
        }
        for t in (await db.scalars(stmt)).all()
    ]
