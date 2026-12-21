from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..deps import get_optional_user
from ..models import Airline, Airport, Flight, User
from ..schemas import AirlineOut, AirportOut, CabinLiteral, Currency
from ..services.availability import flight_availability
from ..services.flight_search import SearchError, search_itineraries
from ..services.seatmap import build_seat_map
from ..services.serializers import flight_dict
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api", tags=["flights"])


@router.get("/airports", response_model=list[AirportOut])
async def airports(q: str | None = None, db: AsyncSession = Depends(get_db)):
    stmt = select(Airport).order_by(Airport.city)
    if q:
        like = f"%{q.lower()}%"
        stmt = stmt.where(
            func.lower(Airport.code).like(like) | func.lower(Airport.city).like(like) | func.lower(Airport.name).like(like)
        )
    return (await db.scalars(stmt)).all()


@router.get("/airlines", response_model=list[AirlineOut])
async def airlines(db: AsyncSession = Depends(get_db)):
    return (await db.scalars(select(Airline).order_by(Airline.name))).all()


@router.get("/flights/search")
async def search_flights(
    origin: str = Query(min_length=3, max_length=3),
    destination: str = Query(min_length=3, max_length=3),
    departure_date: date = Query(),
    return_date: date | None = None,
    trip_type: str = Query("ONE_WAY", pattern="^(ONE_WAY|ROUND_TRIP)$"),
    passengers: int = Query(1, ge=1, le=9),
    cabin_class: CabinLiteral = "ECONOMY",
    currency: Currency = "USD",
    min_price: float | None = Query(None, ge=0),
    max_price: float | None = Query(None, ge=0),
    max_stops: int | None = Query(None, ge=0, le=1),
    airlines: str | None = Query(None, description="Comma separated airline codes"),
    dep_from: str | None = Query(None, description="HH:MM local departure window start"),
    dep_to: str | None = Query(None, description="HH:MM local departure window end"),
    sort: str = "price",
    db: AsyncSession = Depends(get_db),
):
    if trip_type == "ROUND_TRIP":
        if return_date is None:
            raise HTTPException(422, "return_date is required for round trips")
        if return_date < departure_date:
            raise HTTPException(422, "return_date cannot be before departure_date")
    airline_list = [a for a in (airlines or "").split(",") if a]
    kwargs = dict(
        passengers=passengers,
        cabin=cabin_class,
        currency=currency,
        min_price=min_price,
        max_price=max_price,
        max_stops=max_stops,
        airlines=airline_list,
        dep_from=dep_from,
        dep_to=dep_to,
        sort=sort,
    )
    try:
        outbound = await search_itineraries(db, origin, destination, departure_date, **kwargs)
        inbound = (
            await search_itineraries(db, destination, origin, return_date, **kwargs)
            if trip_type == "ROUND_TRIP" and return_date
            else None
        )
    except SearchError as exc:
        raise HTTPException(422, str(exc))
    return {"trip_type": trip_type, "outbound": outbound, "return": inbound}


class LegIn(BaseModel):
    origin: str = Field(min_length=3, max_length=3)
    destination: str = Field(min_length=3, max_length=3)
    date: date


class MultiCityIn(BaseModel):
    legs: list[LegIn] = Field(min_length=2, max_length=6)
    passengers: int = Field(1, ge=1, le=9)
    cabin_class: CabinLiteral = "ECONOMY"
    currency: Currency = "USD"
    max_stops: int | None = Field(None, ge=0, le=1)
    sort: str = "price"


@router.post("/flights/search/multi")
async def search_multi_city(data: MultiCityIn, db: AsyncSession = Depends(get_db)):
    for a, b in zip(data.legs, data.legs[1:]):
        if b.date < a.date:
            raise HTTPException(422, "Legs must be in chronological order")
    try:
        legs = [
            {
                "origin": leg.origin.upper(),
                "destination": leg.destination.upper(),
                "date": leg.date,
                "options": await search_itineraries(
                    db,
                    leg.origin,
                    leg.destination,
                    leg.date,
                    passengers=data.passengers,
                    cabin=data.cabin_class,
                    currency=data.currency,
                    max_stops=data.max_stops,
                    sort=data.sort,
                ),
            }
            for leg in data.legs
        ]
    except SearchError as exc:
        raise HTTPException(422, str(exc))
    return {"trip_type": "MULTI_CITY", "legs": legs}


@router.get("/flights/{flight_id}")
async def get_flight(flight_id: int, db: AsyncSession = Depends(get_db)):
    flight = await db.get(Flight, flight_id)
    if flight is None:
        raise HTTPException(404, "Flight not found")
    avail = await flight_availability(db, [flight.id])
    return flight_dict(flight, avail.get(flight.id))


@router.get("/flights/{flight_id}/seats")
async def seat_map(
    flight_id: int, user: User | None = Depends(get_optional_user), db: AsyncSession = Depends(get_db)
):
    flight = await db.get(Flight, flight_id)
    if flight is None:
        raise HTTPException(404, "Flight not found")
    data = await build_seat_map(db, flight, user.id if user else None)
    data["flight"] = flight_dict(flight)
    return data
