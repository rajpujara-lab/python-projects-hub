"""Flight status changes (admin trigger + background simulator) and passenger notifications."""

import random
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import (
    BookingStatus,
    Flight,
    FlightBooking,
    FlightBookingPassenger,
    FlightStatus,
    FlightStatusEvent,
    Notification,
)
from .serializers import to_local


def _fmt_local(dt: datetime, tz: str) -> str:
    return to_local(dt, tz).strftime("%d %b %H:%M")


async def affected_bookings(db: AsyncSession, flight_id: int) -> list[tuple[int, int]]:
    """(user_id, trip_id) pairs holding a confirmed booking on the flight."""
    rows = await db.execute(
        select(FlightBooking.user_id, FlightBooking.trip_id)
        .distinct()
        .join(FlightBookingPassenger, FlightBookingPassenger.booking_id == FlightBooking.id)
        .where(FlightBookingPassenger.flight_id == flight_id, FlightBooking.status == BookingStatus.CONFIRMED.value)
    )
    return [(u, t) for u, t in rows.all()]


def _describe(flight: Flight) -> tuple[str, str]:
    route = f"{flight.origin_code} → {flight.dest_code}"
    label = f"{flight.flight_number} {route}"
    if flight.status == FlightStatus.DELAYED.value:
        new_dep = flight.departure_time + timedelta(minutes=flight.delay_minutes)
        return (
            f"{label} delayed {flight.delay_minutes} min",
            f"New departure {_fmt_local(new_dep, flight.origin.timezone)} (local). Gate {flight.gate or 'TBA'}.",
        )
    if flight.status == FlightStatus.GATE_CHANGED.value:
        return f"Gate change for {label}", f"Your flight now departs from gate {flight.gate}."
    if flight.status == FlightStatus.BOARDING.value:
        return f"Boarding now: {label}", f"Please proceed to gate {flight.gate or 'TBA'}."
    if flight.status == FlightStatus.CANCELLED.value:
        return f"Flight cancelled: {label}", "The airline cancelled this flight. Cancel your booking for a full refund."
    return f"{label} is back on time", f"Departure {_fmt_local(flight.departure_time, flight.origin.timezone)} (local)."


async def apply_status(
    db: AsyncSession,
    flight: Flight,
    status: str,
    delay_minutes: int | None = None,
    gate: str | None = None,
    source: str = "SIMULATOR",
) -> FlightStatusEvent:
    old = flight.status
    flight.status = status
    if status == FlightStatus.DELAYED.value:
        flight.delay_minutes = delay_minutes if delay_minutes else (flight.delay_minutes or 30)
    elif status == FlightStatus.ON_TIME.value:
        flight.delay_minutes = 0
    elif delay_minutes is not None:
        flight.delay_minutes = delay_minutes
    if status == FlightStatus.GATE_CHANGED.value and not gate:
        gate = random.choice("ABCDE") + str(random.randint(1, 30))
        while gate == flight.gate:
            gate = random.choice("ABCDE") + str(random.randint(1, 30))
    if gate:
        flight.gate = gate
    flight.status_updated_at = datetime.now(timezone.utc)

    event = FlightStatusEvent(
        flight_id=flight.id,
        old_status=old,
        new_status=status,
        delay_minutes=flight.delay_minutes,
        gate=flight.gate,
        source=source,
    )
    db.add(event)
    title, message = _describe(flight)
    for user_id, trip_id in await affected_bookings(db, flight.id):
        db.add(
            Notification(
                user_id=user_id, trip_id=trip_id, flight_id=flight.id, kind="FLIGHT_STATUS", title=title, message=message
            )
        )
    return event


async def simulate_tick(db: AsyncSession, max_changes: int = 3) -> list[dict]:
    """Randomly mutates a few upcoming flights, favouring those with confirmed bookings."""
    now = datetime.now(timezone.utc)
    booked_ids = (
        await db.scalars(
            select(FlightBookingPassenger.flight_id)
            .distinct()
            .join(FlightBooking, FlightBooking.id == FlightBookingPassenger.booking_id)
            .where(FlightBooking.status == BookingStatus.CONFIRMED.value)
        )
    ).all()
    candidates = (
        await db.scalars(
            select(Flight).where(
                Flight.departure_time > now,
                Flight.departure_time < now + timedelta(days=3),
                Flight.status != FlightStatus.CANCELLED.value,
            )
        )
    ).unique().all()
    booked_candidates = [f for f in candidates if f.id in set(booked_ids)]
    pool = booked_candidates or candidates
    if not pool:
        later = (
            await db.scalars(
                select(Flight)
                .where(Flight.departure_time > now, Flight.status != FlightStatus.CANCELLED.value)
                .order_by(Flight.departure_time)
                .limit(25)
            )
        ).unique().all()
        pool = list(later)
    changes: list[dict] = []
    for flight in random.sample(pool, min(max_changes, len(pool))):
        choice = _pick_transition(flight, now)
        if choice is None:
            continue
        status, delay = choice
        await apply_status(db, flight, status, delay_minutes=delay)
        changes.append({"flight_id": flight.id, "flight_number": flight.flight_number, "status": status, "delay_minutes": flight.delay_minutes, "gate": flight.gate})
    await db.commit()
    return changes


def _pick_transition(flight: Flight, now: datetime) -> tuple[str, int | None] | None:
    hours_out = (flight.departure_time - now).total_seconds() / 3600
    options: list[tuple[str, int | None, int]] = []
    if flight.status in (FlightStatus.ON_TIME.value, FlightStatus.GATE_CHANGED.value):
        options = [
            (FlightStatus.DELAYED.value, random.choice([15, 30, 45, 60, 90, 120]), 35),
            (FlightStatus.GATE_CHANGED.value, None, 30),
            (FlightStatus.CANCELLED.value, None, 4),
        ]
        if hours_out <= 2:
            options.append((FlightStatus.BOARDING.value, None, 31))
    elif flight.status == FlightStatus.DELAYED.value:
        options = [
            (FlightStatus.DELAYED.value, (flight.delay_minutes or 0) + random.choice([15, 30]), 25),
            (FlightStatus.ON_TIME.value, None, 25),
            (FlightStatus.GATE_CHANGED.value, None, 25),
            (FlightStatus.CANCELLED.value, None, 5),
        ]
        if hours_out <= 2:
            options.append((FlightStatus.BOARDING.value, None, 20))
    elif flight.status == FlightStatus.BOARDING.value:
        options = [(FlightStatus.GATE_CHANGED.value, None, 100)]
    if not options:
        return None
    pick = random.choices(options, weights=[o[2] for o in options])[0]
    return pick[0], pick[1]
