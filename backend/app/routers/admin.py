from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..deps import require_admin
from ..models import (
    Airline,
    Airport,
    BookingStatus,
    Flight,
    FlightBooking,
    FlightBookingPassenger,
    FlightSeat,
    Hotel,
    HotelBooking,
    HotelRoom,
    Payment,
    PaymentStatus,
    User,
)
from ..schemas import (
    AirlineIn,
    AirlineOut,
    AirportIn,
    AirportOut,
    FlightIn,
    FlightStatusIn,
    FlightUpdate,
    HotelIn,
    HotelRoomIn,
)
from ..services import status_sim
from ..services.availability import flight_availability
from ..services.pricing import CURRENCIES
from ..services.seatmap import generate_seats
from ..services.serializers import flight_dict, hotel_dict, room_dict

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])


# ---- airports ---------------------------------------------------------------------
@router.post("/airports", response_model=AirportOut, status_code=201)
async def create_airport(data: AirportIn, db: AsyncSession = Depends(get_db)):
    code = data.code.upper()
    if await db.get(Airport, code):
        raise HTTPException(409, "Airport code already exists")
    airport = Airport(**{**data.model_dump(), "code": code})
    db.add(airport)
    await db.commit()
    return airport


@router.put("/airports/{code}", response_model=AirportOut)
async def update_airport(code: str, data: AirportIn, db: AsyncSession = Depends(get_db)):
    airport = await db.get(Airport, code.upper())
    if airport is None:
        raise HTTPException(404, "Airport not found")
    for k, v in data.model_dump(exclude={"code"}).items():
        setattr(airport, k, v)
    await db.commit()
    return airport


@router.delete("/airports/{code}", status_code=204)
async def delete_airport(code: str, db: AsyncSession = Depends(get_db)):
    airport = await db.get(Airport, code.upper())
    if airport is None:
        raise HTTPException(404, "Airport not found")
    used = await db.scalar(
        select(func.count(Flight.id)).where((Flight.origin_code == airport.code) | (Flight.dest_code == airport.code))
    )
    if used:
        raise HTTPException(409, f"{used} flight(s) still use this airport")
    await db.delete(airport)
    await db.commit()


# ---- airlines ---------------------------------------------------------------------
@router.post("/airlines", response_model=AirlineOut, status_code=201)
async def create_airline(data: AirlineIn, db: AsyncSession = Depends(get_db)):
    code = data.code.upper()
    if await db.get(Airline, code):
        raise HTTPException(409, "Airline code already exists")
    airline = Airline(**{**data.model_dump(), "code": code})
    db.add(airline)
    await db.commit()
    return airline


@router.put("/airlines/{code}", response_model=AirlineOut)
async def update_airline(code: str, data: AirlineIn, db: AsyncSession = Depends(get_db)):
    airline = await db.get(Airline, code.upper())
    if airline is None:
        raise HTTPException(404, "Airline not found")
    airline.name, airline.country = data.name, data.country
    await db.commit()
    return airline


@router.delete("/airlines/{code}", status_code=204)
async def delete_airline(code: str, db: AsyncSession = Depends(get_db)):
    airline = await db.get(Airline, code.upper())
    if airline is None:
        raise HTTPException(404, "Airline not found")
    if await db.scalar(select(func.count(Flight.id)).where(Flight.airline_code == airline.code)):
        raise HTTPException(409, "Flights still reference this airline")
    await db.delete(airline)
    await db.commit()


# ---- flights ----------------------------------------------------------------------
@router.get("/flights")
async def list_flights(
    q: str | None = None,
    status: str | None = None,
    upcoming_only: bool = True,
    booked_only: bool = False,
    limit: int = Query(25, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Flight)
    count = select(func.count(Flight.id))
    conds = []
    if booked_only:
        conds.append(Flight.id.in_(select(FlightBookingPassenger.flight_id)))
    if q:
        like = f"%{q.upper()}%"
        conds.append(
            func.upper(Flight.flight_number).like(like) | (Flight.origin_code == q.upper()) | (Flight.dest_code == q.upper())
        )
    if status:
        conds.append(Flight.status == status)
    if upcoming_only:
        conds.append(Flight.departure_time > datetime.now(timezone.utc) - timedelta(hours=6))
    for c in conds:
        stmt, count = stmt.where(c), count.where(c)
    flights = (await db.scalars(stmt.order_by(Flight.departure_time).limit(limit).offset(offset))).unique().all()
    avail = await flight_availability(db, [f.id for f in flights])
    return {"total": await db.scalar(count), "items": [flight_dict(f, avail.get(f.id)) for f in flights]}


async def _validate_flight_refs(db: AsyncSession, airline: str, origin: str, dest: str) -> None:
    if not await db.get(Airline, airline):
        raise HTTPException(422, f"Unknown airline {airline}")
    for code in (origin, dest):
        if not await db.get(Airport, code):
            raise HTTPException(422, f"Unknown airport {code}")


async def _reload_flight(db: AsyncSession, flight_id: int) -> Flight:
    """Re-selects with eager relationships (airline/airports) refreshed after writes."""
    return (
        await db.execute(select(Flight).where(Flight.id == flight_id).execution_options(populate_existing=True))
    ).unique().scalar_one()


@router.post("/flights", status_code=201)
async def create_flight(data: FlightIn, db: AsyncSession = Depends(get_db)):
    payload = data.model_dump()
    payload["airline_code"] = payload["airline_code"].upper()
    payload["origin_code"] = payload["origin_code"].upper()
    payload["dest_code"] = payload["dest_code"].upper()
    await _validate_flight_refs(db, payload["airline_code"], payload["origin_code"], payload["dest_code"])
    flight = Flight(**payload)
    db.add(flight)
    await db.flush()
    await generate_seats(db, flight.id, flight.layout)
    await db.commit()
    flight = await _reload_flight(db, flight.id)
    return flight_dict(flight, (await flight_availability(db, [flight.id])).get(flight.id))


@router.put("/flights/{flight_id}")
async def update_flight(flight_id: int, data: FlightUpdate, db: AsyncSession = Depends(get_db)):
    flight = await db.get(Flight, flight_id)
    if flight is None:
        raise HTTPException(404, "Flight not found")
    changes = data.model_dump(exclude_unset=True)
    if "airline_code" in changes and not await db.get(Airline, changes["airline_code"].upper()):
        raise HTTPException(422, "Unknown airline")
    for k, v in changes.items():
        setattr(flight, k, v.upper() if k == "airline_code" else v)
    if flight.arrival_time <= flight.departure_time:
        await db.rollback()
        raise HTTPException(422, "Arrival must be after departure")
    await db.commit()
    flight = await _reload_flight(db, flight_id)
    return flight_dict(flight, (await flight_availability(db, [flight.id])).get(flight.id))


@router.delete("/flights/{flight_id}", status_code=204)
async def delete_flight(flight_id: int, db: AsyncSession = Depends(get_db)):
    flight = await db.get(Flight, flight_id)
    if flight is None:
        raise HTTPException(404, "Flight not found")
    if await db.scalar(select(func.count(FlightBookingPassenger.id)).where(FlightBookingPassenger.flight_id == flight_id)):
        raise HTTPException(409, "Flight has bookings; mark it CANCELLED instead")
    await db.delete(flight)
    await db.commit()


@router.post("/flights/{flight_id}/status")
async def set_flight_status(flight_id: int, data: FlightStatusIn, db: AsyncSession = Depends(get_db)):
    """Admin simulator panel: force a status change; passengers are notified immediately."""
    flight = await db.get(Flight, flight_id)
    if flight is None:
        raise HTTPException(404, "Flight not found")
    if data.status == "DELAYED" and not data.delay_minutes:
        raise HTTPException(422, "delay_minutes is required for DELAYED")
    await status_sim.apply_status(db, flight, data.status, data.delay_minutes, data.gate, source="ADMIN")
    await db.commit()
    return flight_dict(flight)


@router.post("/simulate")
async def run_simulation(count: int = Query(3, ge=1, le=20), db: AsyncSession = Depends(get_db)):
    return {"changes": await status_sim.simulate_tick(db, max_changes=count)}


# ---- hotels & rooms ---------------------------------------------------------------
@router.get("/hotels")
async def list_hotels(db: AsyncSession = Depends(get_db)):
    hotels = (await db.scalars(select(Hotel).order_by(Hotel.city, Hotel.name))).unique().all()
    return [{**hotel_dict(h), "is_active": h.is_active} for h in hotels]


@router.post("/hotels", status_code=201)
async def create_hotel(data: HotelIn, db: AsyncSession = Depends(get_db)):
    hotel = Hotel(**data.model_dump())
    db.add(hotel)
    await db.commit()
    await db.refresh(hotel)
    return hotel_dict(hotel)


@router.put("/hotels/{hotel_id}")
async def update_hotel(hotel_id: int, data: HotelIn, db: AsyncSession = Depends(get_db)):
    hotel = await db.get(Hotel, hotel_id)
    if hotel is None:
        raise HTTPException(404, "Hotel not found")
    for k, v in data.model_dump().items():
        setattr(hotel, k, v)
    await db.commit()
    return {**hotel_dict(hotel), "is_active": hotel.is_active}


@router.delete("/hotels/{hotel_id}", status_code=204)
async def delete_hotel(hotel_id: int, db: AsyncSession = Depends(get_db)):
    hotel = await db.get(Hotel, hotel_id)
    if hotel is None:
        raise HTTPException(404, "Hotel not found")
    if await db.scalar(select(func.count(HotelBooking.id)).where(HotelBooking.hotel_id == hotel_id)):
        raise HTTPException(409, "Hotel has bookings; deactivate it instead (is_active = false)")
    await db.delete(hotel)
    await db.commit()


@router.post("/hotels/{hotel_id}/rooms", status_code=201)
async def create_room(hotel_id: int, data: HotelRoomIn, db: AsyncSession = Depends(get_db)):
    if await db.get(Hotel, hotel_id) is None:
        raise HTTPException(404, "Hotel not found")
    room = HotelRoom(hotel_id=hotel_id, **data.model_dump())
    db.add(room)
    await db.commit()
    return room_dict(room)


@router.put("/rooms/{room_id}")
async def update_room(room_id: int, data: HotelRoomIn, db: AsyncSession = Depends(get_db)):
    room = await db.get(HotelRoom, room_id)
    if room is None:
        raise HTTPException(404, "Room type not found")
    for k, v in data.model_dump().items():
        setattr(room, k, v)
    await db.commit()
    return room_dict(room)


@router.delete("/rooms/{room_id}", status_code=204)
async def delete_room(room_id: int, db: AsyncSession = Depends(get_db)):
    room = await db.get(HotelRoom, room_id)
    if room is None:
        raise HTTPException(404, "Room type not found")
    if await db.scalar(select(func.count(HotelBooking.id)).where(HotelBooking.room_id == room_id)):
        raise HTTPException(409, "Room type has bookings and cannot be deleted")
    await db.delete(room)
    await db.commit()


# ---- metrics ----------------------------------------------------------------------
@router.get("/metrics")
async def metrics(db: AsyncSession = Depends(get_db)):
    now = datetime.now(timezone.utc)

    async def count(model, *where):
        return await db.scalar(select(func.count(model.id)).where(*where)) or 0

    flight_confirmed = await count(FlightBooking, FlightBooking.status == BookingStatus.CONFIRMED.value)
    hotel_confirmed = await count(HotelBooking, HotelBooking.status == BookingStatus.CONFIRMED.value)
    cancelled = await count(FlightBooking, FlightBooking.status == BookingStatus.CANCELLED.value) + await count(
        HotelBooking, HotelBooking.status == BookingStatus.CANCELLED.value
    )

    rows = await db.execute(
        select(Payment.booking_type, Payment.currency, func.sum(Payment.amount), func.sum(Payment.refunded_amount))
        .where(
            Payment.status.in_(
                [PaymentStatus.SUCCEEDED.value, PaymentStatus.PARTIALLY_REFUNDED.value, PaymentStatus.REFUNDED.value]
            )
        )
        .group_by(Payment.booking_type, Payment.currency)
    )
    gross = {"FLIGHT": 0.0, "HOTEL": 0.0}
    refunded = 0.0
    for kind, cur, amount, ref in rows.all():
        rate = float(CURRENCIES[cur])
        gross[kind] = gross.get(kind, 0.0) + float(amount or 0) / rate
        refunded += float(ref or 0) / rate

    # seat occupancy of future flights
    seat_total = await db.scalar(
        select(func.count(FlightSeat.id)).join(Flight, Flight.id == FlightSeat.flight_id).where(Flight.departure_time > now)
    ) or 0
    seat_booked = await db.scalar(
        select(func.count(FlightSeat.id))
        .join(Flight, Flight.id == FlightSeat.flight_id)
        .where(Flight.departure_time > now, FlightSeat.is_booked.is_(True))
    ) or 0

    # hotel occupancy over the next 30 days
    today = date.today()
    horizon = today + timedelta(days=30)
    hotels = (await db.scalars(select(Hotel).where(Hotel.is_active.is_(True)))).unique().all()
    bookings = (
        await db.scalars(
            select(HotelBooking).where(
                HotelBooking.status == BookingStatus.CONFIRMED.value,
                HotelBooking.check_in < horizon,
                HotelBooking.check_out > today,
            )
        )
    ).unique().all()
    nights_by_hotel: dict[int, int] = {}
    for b in bookings:
        overlap = (min(b.check_out, horizon) - max(b.check_in, today)).days
        nights_by_hotel[b.hotel_id] = nights_by_hotel.get(b.hotel_id, 0) + max(0, overlap) * b.rooms_count
    occupancy, cap_total, used_total = [], 0, 0
    for h in hotels:
        capacity = sum(r.total_inventory for r in h.rooms) * 30
        used = nights_by_hotel.get(h.id, 0)
        cap_total += capacity
        used_total += used
        occupancy.append(
            {"hotel_id": h.id, "name": h.name, "city": h.city, "occupancy_pct": round(used / capacity * 100, 1) if capacity else 0.0}
        )
    occupancy.sort(key=lambda x: -x["occupancy_pct"])

    # bookings per day, last 14 days
    since = now - timedelta(days=13)
    daily: dict[str, dict] = {
        (today - timedelta(days=i)).isoformat(): {"date": (today - timedelta(days=i)).isoformat(), "flights": 0, "hotels": 0}
        for i in range(13, -1, -1)
    }
    for (created,) in (await db.execute(select(FlightBooking.created_at).where(FlightBooking.created_at >= since))).all():
        key = created.date().isoformat()
        if key in daily:
            daily[key]["flights"] += 1
    for (created,) in (await db.execute(select(HotelBooking.created_at).where(HotelBooking.created_at >= since))).all():
        key = created.date().isoformat()
        if key in daily:
            daily[key]["hotels"] += 1

    status_counts = dict((await db.execute(select(Flight.status, func.count(Flight.id)).where(Flight.departure_time > now).group_by(Flight.status))).all())

    return {
        "currency": "USD",
        "total_bookings": flight_confirmed + hotel_confirmed,
        "flight_bookings": flight_confirmed,
        "hotel_bookings": hotel_confirmed,
        "cancelled_bookings": cancelled,
        "users": await count(User),
        "revenue": {
            "flights": round(gross["FLIGHT"], 2),
            "hotels": round(gross["HOTEL"], 2),
            "refunded": round(refunded, 2),
            "net": round(gross["FLIGHT"] + gross["HOTEL"] - refunded, 2),
        },
        "flight_occupancy_pct": round(seat_booked / seat_total * 100, 1) if seat_total else 0.0,
        "hotel_occupancy_pct": round(used_total / cap_total * 100, 1) if cap_total else 0.0,
        "hotel_occupancy": occupancy,
        "bookings_by_day": list(daily.values()),
        "flight_status_counts": status_counts,
    }
