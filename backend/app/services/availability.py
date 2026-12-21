"""Inventory availability: flight seats and hotel rooms."""

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import and_, case, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import (
    BookingStatus,
    CheckoutSession,
    CheckoutStatus,
    FlightSeat,
    HotelBooking,
    HotelRoom,
    RoomHold,
)


class InventoryError(Exception):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ----------------------------------------------------------------------------- flights
async def flight_availability(db: AsyncSession, flight_ids: list[int]) -> dict[int, dict]:
    """Per flight: total seats, booked/held count and available seats per cabin."""
    if not flight_ids:
        return {}
    now = _now()
    free = and_(
        FlightSeat.is_booked.is_(False),
        or_(FlightSeat.locked_until.is_(None), FlightSeat.locked_until <= now),
    )
    stmt = (
        select(
            FlightSeat.flight_id,
            FlightSeat.cabin_class,
            func.count(FlightSeat.id),
            func.sum(case((free, 1), else_=0)),
        )
        .where(FlightSeat.flight_id.in_(flight_ids))
        .group_by(FlightSeat.flight_id, FlightSeat.cabin_class)
    )
    result: dict[int, dict] = defaultdict(lambda: {"total": 0, "available": 0, "cabins": {}})
    for flight_id, cabin, total, available in (await db.execute(stmt)).all():
        r = result[flight_id]
        r["total"] += total
        r["available"] += int(available or 0)
        r["cabins"][cabin] = int(available or 0)
    return result


def load_factor(info: dict | None) -> float:
    if not info or not info["total"]:
        return 0.0
    return 1 - info["available"] / info["total"]


async def hold_seats(db: AsyncSession, user_id: int, seat_ids: list[int], until: datetime) -> None:
    """Atomically lock seats; raises InventoryError (without side effects) if any is taken."""
    if len(set(seat_ids)) != len(seat_ids):
        raise InventoryError("The same seat was selected more than once")
    now = _now()
    res = await db.execute(
        update(FlightSeat)
        .where(
            FlightSeat.id.in_(seat_ids),
            FlightSeat.is_booked.is_(False),
            or_(
                FlightSeat.locked_until.is_(None),
                FlightSeat.locked_until <= now,
                FlightSeat.locked_by_user_id == user_id,
            ),
        )
        .values(locked_until=until, locked_by_user_id=user_id)
    )
    if res.rowcount != len(seat_ids):
        await db.rollback()
        raise InventoryError("One or more selected seats are no longer available")


async def release_seats(db: AsyncSession, user_id: int, seat_ids: list[int]) -> None:
    if not seat_ids:
        return
    await db.execute(
        update(FlightSeat)
        .where(FlightSeat.id.in_(seat_ids), FlightSeat.is_booked.is_(False), FlightSeat.locked_by_user_id == user_id)
        .values(locked_until=None, locked_by_user_id=None)
    )


# ----------------------------------------------------------------------------- hotels
async def room_availability(
    db: AsyncSession,
    rooms: list[HotelRoom],
    check_in: date,
    check_out: date,
    exclude_session_id: str | None = None,
) -> dict[int, int]:
    """Rooms still free for the whole stay.

    Overlapping reservations are found with `existing.check_in < requested_out AND existing.check_out > requested_in`;
    the result is the minimum free inventory across the individual nights of the stay, which is exact even when
    overlapping bookings do not overlap each other.
    """
    if not rooms:
        return {}
    room_ids = [r.id for r in rooms]
    now = _now()

    bookings = (
        await db.execute(
            select(HotelBooking.room_id, HotelBooking.check_in, HotelBooking.check_out, HotelBooking.rooms_count).where(
                HotelBooking.room_id.in_(room_ids),
                HotelBooking.status == BookingStatus.CONFIRMED.value,
                HotelBooking.check_in < check_out,
                HotelBooking.check_out > check_in,
            )
        )
    ).all()
    hold_query = (
        select(RoomHold.room_id, RoomHold.check_in, RoomHold.check_out, RoomHold.rooms_count)
        .join(CheckoutSession, CheckoutSession.id == RoomHold.session_id)
        .where(
            RoomHold.room_id.in_(room_ids),
            RoomHold.expires_at > now,
            CheckoutSession.status == CheckoutStatus.HELD.value,
            RoomHold.check_in < check_out,
            RoomHold.check_out > check_in,
        )
    )
    if exclude_session_id:
        hold_query = hold_query.where(RoomHold.session_id != exclude_session_id)
    holds = (await db.execute(hold_query)).all()

    nights = [check_in + timedelta(days=i) for i in range((check_out - check_in).days)]
    usage: dict[int, dict[date, int]] = defaultdict(lambda: defaultdict(int))
    for room_id, ci, co, count in [*bookings, *holds]:
        for night in nights:
            if ci <= night < co:
                usage[room_id][night] += count
    return {
        r.id: max(0, r.total_inventory - (max(usage[r.id].values()) if usage[r.id] else 0)) for r in rooms
    }
