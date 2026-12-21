from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..models import Airport, Hotel
from ..schemas import Currency
from ..services.availability import room_availability
from ..services.pricing import convert, hotel_quote_usd, nights_between
from ..services.serializers import hotel_dict, room_dict

router = APIRouter(prefix="/api/hotels", tags=["hotels"])


def _validate_dates(check_in: date, check_out: date) -> int:
    if check_out <= check_in:
        raise HTTPException(422, "Check-out must be after check-in")
    if check_in < date.today():
        raise HTTPException(422, "Check-in cannot be in the past")
    nights = nights_between(check_in, check_out)
    if nights > 60:
        raise HTTPException(422, "Maximum stay is 60 nights")
    return nights


def _room_offer(room, available: int, nights: int, rooms: int, hotel: Hotel, currency: str) -> dict:
    q = hotel_quote_usd(room.price_per_night, nights, rooms, hotel.tax_rate)
    d = room_dict(room, available)
    d["quote"] = {
        "currency": currency,
        "nightly_rate": float(convert(q["nightly_rate"], currency)),
        "nights": nights,
        "rooms": rooms,
        "subtotal": float(convert(q["subtotal"], currency)),
        "discount": float(convert(q["discount"], currency)),
        "taxes": float(convert(q["taxes"], currency)),
        "total": float(convert(q["subtotal"] - q["discount"], currency) + convert(q["taxes"], currency)),
    }
    return d


@router.get("/cities")
async def cities(db: AsyncSession = Depends(get_db)):
    rows = await db.execute(
        select(Hotel.city, Hotel.country, func.count(Hotel.id)).where(Hotel.is_active.is_(True)).group_by(Hotel.city, Hotel.country).order_by(Hotel.city)
    )
    return [{"city": c, "country": k, "hotels": n} for c, k, n in rows.all()]


@router.get("/search")
async def search_hotels(
    city: str = Query(min_length=2),
    check_in: date = Query(),
    check_out: date = Query(),
    rooms: int = Query(1, ge=1, le=10),
    guests: int = Query(1, ge=1, le=40),
    min_stars: int | None = Query(None, ge=1, le=5),
    max_price: float | None = Query(None, ge=0, description="Max nightly rate in selected currency"),
    amenities: str | None = None,
    currency: Currency = "USD",
    sort: str = Query("price", pattern="^(price|rating|name)$"),
    db: AsyncSession = Depends(get_db),
):
    nights = _validate_dates(check_in, check_out)
    term = city.strip()
    if len(term) == 3:  # accept an IATA code too
        ap = await db.get(Airport, term.upper())
        if ap:
            term = ap.city
    stmt = select(Hotel).where(Hotel.is_active.is_(True), func.lower(Hotel.city).like(f"%{term.lower()}%"))
    if min_stars:
        stmt = stmt.where(Hotel.star_rating >= min_stars)
    hotels = (await db.scalars(stmt)).unique().all()
    wanted = {a.strip().lower() for a in (amenities or "").split(",") if a.strip()}

    results = []
    for hotel in hotels:
        if wanted and not wanted <= {a.lower() for a in hotel.amenities_json or []}:
            continue
        avail = await room_availability(db, hotel.rooms, check_in, check_out)
        offers = [
            _room_offer(r, avail[r.id], nights, rooms, hotel, currency)
            for r in hotel.rooms
            if avail[r.id] >= rooms and r.max_guests * rooms >= guests
        ]
        if not offers:
            continue
        offers.sort(key=lambda o: o["quote"]["total"])
        cheapest = offers[0]
        if max_price is not None and float(convert(cheapest["price_per_night"], currency)) > max_price:
            continue
        d = hotel_dict(hotel, with_rooms=False)
        d.update(
            rooms=offers,
            from_price_per_night=float(convert(cheapest["price_per_night"], currency)),
            from_total=cheapest["quote"]["total"],
            currency=currency,
        )
        results.append(d)
    keys = {
        "price": lambda h: h["from_price_per_night"],
        "rating": lambda h: (-h["star_rating"], h["from_price_per_night"]),
        "name": lambda h: h["name"],
    }
    results.sort(key=keys[sort])
    return {"check_in": check_in, "check_out": check_out, "nights": nights, "results": results}


@router.get("/{hotel_id}")
async def hotel_detail(
    hotel_id: int,
    check_in: date | None = None,
    check_out: date | None = None,
    rooms: int = Query(1, ge=1, le=10),
    guests: int = Query(1, ge=1, le=40),
    currency: Currency = "USD",
    db: AsyncSession = Depends(get_db),
):
    hotel = await db.get(Hotel, hotel_id)
    if hotel is None or not hotel.is_active:
        raise HTTPException(404, "Hotel not found")
    d = hotel_dict(hotel, with_rooms=False)
    if check_in and check_out:
        nights = _validate_dates(check_in, check_out)
        avail = await room_availability(db, hotel.rooms, check_in, check_out)
        d["rooms"] = [
            {**_room_offer(r, avail[r.id], nights, rooms, hotel, currency), "fits_party": r.max_guests * rooms >= guests and avail[r.id] >= rooms}
            for r in hotel.rooms
        ]
    else:
        d["rooms"] = [room_dict(r) for r in hotel.rooms]
    return d
