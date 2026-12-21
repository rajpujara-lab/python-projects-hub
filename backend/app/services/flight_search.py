from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Airport, Flight, FlightStatus
from .availability import flight_availability, load_factor
from .pricing import CABIN_MODIFIERS, FLIGHT_TAX_RATE, convert, demand_multiplier, fare_usd, money
from .serializers import flight_dict, to_local

MIN_LAYOVER = timedelta(minutes=45)
MAX_LAYOVER = timedelta(hours=12)


class SearchError(ValueError):
    pass


def _day_window(day: date, tz_name: str) -> tuple[datetime, datetime]:
    tz = ZoneInfo(tz_name)
    start = datetime.combine(day, time.min, tzinfo=tz)
    return start.astimezone(timezone.utc), (start + timedelta(days=1)).astimezone(timezone.utc)


def _parse_hhmm(value: str | None) -> time | None:
    if not value:
        return None
    try:
        h, m = value.split(":")
        return time(int(h), int(m))
    except ValueError as exc:
        raise SearchError("Time filters must be HH:MM") from exc


async def search_itineraries(
    db: AsyncSession,
    origin: str,
    destination: str,
    day: date,
    passengers: int = 1,
    cabin: str = "ECONOMY",
    currency: str = "USD",
    min_price: float | None = None,
    max_price: float | None = None,
    max_stops: int | None = None,
    airlines: list[str] | None = None,
    dep_from: str | None = None,
    dep_to: str | None = None,
    sort: str = "price",
) -> list[dict]:
    origin, destination = origin.upper(), destination.upper()
    if origin == destination:
        raise SearchError("Origin and destination must differ")
    if cabin not in CABIN_MODIFIERS:
        raise SearchError("Unknown cabin class")
    if not 1 <= passengers <= 9:
        raise SearchError("Passengers must be between 1 and 9")
    airports = {a.code: a for a in (await db.scalars(select(Airport).where(Airport.code.in_([origin, destination])))).all()}
    for code in (origin, destination):
        if code not in airports:
            raise SearchError(f"Unknown airport code {code}")

    now = datetime.now(timezone.utc)
    win_start, win_end = _day_window(day, airports[origin].timezone)
    not_cancelled = Flight.status != FlightStatus.CANCELLED.value

    direct = (
        await db.scalars(
            select(Flight).where(
                Flight.origin_code == origin,
                Flight.dest_code == destination,
                Flight.departure_time >= max(win_start, now + timedelta(hours=1)),
                Flight.departure_time < win_end,
                not_cancelled,
            )
        )
    ).unique().all()

    firsts = (
        await db.scalars(
            select(Flight).where(
                Flight.origin_code == origin,
                Flight.dest_code != destination,
                Flight.departure_time >= max(win_start, now + timedelta(hours=1)),
                Flight.departure_time < win_end,
                not_cancelled,
            )
        )
    ).unique().all()
    seconds: list[Flight] = []
    if firsts:
        hubs = {f.dest_code for f in firsts}
        seconds = list(
            (
                await db.scalars(
                    select(Flight).where(
                        Flight.origin_code.in_(hubs),
                        Flight.dest_code == destination,
                        Flight.departure_time >= win_start,
                        Flight.departure_time < win_end + MAX_LAYOVER + timedelta(days=1),
                        not_cancelled,
                    )
                )
            ).unique().all()
        )

    combos: list[list[Flight]] = [[f] for f in direct]
    for a in firsts:
        for b in seconds:
            if b.origin_code == a.dest_code and MIN_LAYOVER <= b.departure_time - a.arrival_time <= MAX_LAYOVER:
                combos.append([a, b])

    flight_ids = sorted({f.id for combo in combos for f in combo})
    avail = await flight_availability(db, flight_ids)

    dep_from_t, dep_to_t = _parse_hhmm(dep_from), _parse_hhmm(dep_to)
    airline_set = {a.upper() for a in airlines or []}
    results: list[dict] = []
    for combo in combos:
        stops = len(combo) - 1
        if max_stops is not None and stops > max_stops:
            continue
        if airline_set and not all(f.airline_code in airline_set for f in combo):
            continue
        local_dep = to_local(combo[0].departure_time, combo[0].origin.timezone).time()
        if dep_from_t and local_dep < dep_from_t:
            continue
        if dep_to_t and local_dep > dep_to_t:
            continue
        seats_left = min(avail.get(f.id, {"cabins": {}})["cabins"].get(cabin, 0) for f in combo)
        if seats_left < passengers:
            continue

        fare = sum(
            (
                fare_usd(f.base_price, CABIN_MODIFIERS[cabin], demand_multiplier(f.departure_time, load_factor(avail.get(f.id))))
                for f in combo
            ),
            Decimal(0),
        )
        per_pax = convert(fare * (1 + FLIGHT_TAX_RATE), currency)
        if min_price is not None and per_pax < Decimal(str(min_price)):
            continue
        if max_price is not None and per_pax > Decimal(str(max_price)):
            continue

        layovers = [
            {
                "airport_code": a.dest_code,
                "city": a.destination.city,
                "minutes": int((b.departure_time - a.arrival_time).total_seconds() // 60),
            }
            for a, b in zip(combo, combo[1:])
        ]
        results.append(
            {
                "id": "-".join(str(f.id) for f in combo),
                "segments": [flight_dict(f, avail.get(f.id)) for f in combo],
                "stops": stops,
                "layovers": layovers,
                "duration_minutes": int((combo[-1].arrival_time - combo[0].departure_time).total_seconds() // 60),
                "departure_time": combo[0].departure_time,
                "arrival_time": combo[-1].arrival_time,
                "cabin_class": cabin,
                "currency": currency,
                "price_per_passenger": float(per_pax),
                "total_price": float(money(per_pax * passengers)),
                "seats_left": seats_left,
            }
        )

    keys = {
        "price": lambda r: (r["price_per_passenger"], r["duration_minutes"]),
        "duration": lambda r: (r["duration_minutes"], r["price_per_passenger"]),
        "departure": lambda r: r["departure_time"],
        "arrival": lambda r: r["arrival_time"],
    }
    if sort not in keys:
        raise SearchError("sort must be one of price, duration, departure, arrival")
    results.sort(key=keys[sort])
    return results
