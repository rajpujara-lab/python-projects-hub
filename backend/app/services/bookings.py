"""Booking serialization, cancellation with automated refund calculation, and seat changes."""

from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import (
    BookingStatus,
    FlightBooking,
    FlightSeat,
    FlightStatus,
    HotelBooking,
    Notification,
    Payment,
    PaymentStatus,
)
from .pricing import money
from .serializers import flight_dict, hotel_dict

HOTEL_CHECKIN_TIME = time(14, 0)
HOTEL_CHECKOUT_TIME = time(11, 0)


class BookingError(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def _now() -> datetime:
    return datetime.now(timezone.utc)


def hotel_checkin_dt(b: HotelBooking) -> datetime:
    return datetime.combine(b.check_in, HOTEL_CHECKIN_TIME, tzinfo=ZoneInfo(b.hotel.timezone))


def hotel_checkout_dt(b: HotelBooking) -> datetime:
    return datetime.combine(b.check_out, HOTEL_CHECKOUT_TIME, tzinfo=ZoneInfo(b.hotel.timezone))


# ----------------------------------------------------------------------------- serializers
def flight_booking_dict(b: FlightBooking, public: bool = False) -> dict:
    segs: dict[int, dict] = {}
    for p in b.passengers:
        seg = segs.setdefault(p.flight_id, {"flight": flight_dict(p.flight), "passengers": []})
        seg["passengers"].append(
            {
                "row_id": p.id,
                "full_name": p.full_name,
                "seat_id": p.seat_id,
                "seat_number": p.seat.seat_number,
                "cabin_class": p.seat.cabin_class,
                "ticket_number": p.ticket_number,
                "frequent_flyer_no": p.frequent_flyer_no,
            }
        )
    ordered = sorted(segs.values(), key=lambda s: s["flight"]["departure_time"])
    d = {
        "id": b.id,
        "trip_id": b.trip_id,
        "pnr": b.pnr,
        "status": b.status,
        "total_amount": float(b.total_amount),
        "currency": b.currency,
        "refund_amount": float(b.refund_amount or 0),
        "cancelled_at": b.cancelled_at,
        "created_at": b.created_at,
        "segments": ordered,
    }
    if public:  # read-only share links must not leak PNR / ticket numbers / names
        d.pop("pnr"), d.pop("total_amount"), d.pop("refund_amount")
        for seg in d["segments"]:
            seg["passengers"] = [{"seat_number": p["seat_number"], "cabin_class": p["cabin_class"]} for p in seg["passengers"]]
    return d


def hotel_booking_dict(b: HotelBooking, public: bool = False) -> dict:
    d = {
        "id": b.id,
        "trip_id": b.trip_id,
        "confirmation_code": b.confirmation_code,
        "status": b.status,
        "hotel": hotel_dict(b.hotel, with_rooms=False),
        "room": {"id": b.room.id, "room_type": b.room.room_type, "bed_type": b.room.bed_type},
        "check_in": b.check_in,
        "check_out": b.check_out,
        "nights": (b.check_out - b.check_in).days,
        "rooms_count": b.rooms_count,
        "guests": b.guests,
        "guest_name": b.guest_name,
        "total_amount": float(b.total_amount),
        "tax_amount": float(b.tax_amount or 0),
        "currency": b.currency,
        "refund_amount": float(b.refund_amount or 0),
        "cancelled_at": b.cancelled_at,
        "created_at": b.created_at,
    }
    if public:
        for k in ("confirmation_code", "total_amount", "tax_amount", "refund_amount", "guest_name"):
            d.pop(k)
    return d


# ----------------------------------------------------------------------------- refund quotes
def quote_flight_refund(b: FlightBooking, now: datetime | None = None) -> dict:
    now = now or _now()
    if b.status == BookingStatus.CANCELLED.value:
        raise BookingError(409, "Booking is already cancelled")
    flights = {p.flight_id: p.flight for p in b.passengers}.values()
    earliest = min(f.departure_time + timedelta(minutes=f.delay_minutes or 0) for f in flights)
    airline_cancelled = any(f.status == FlightStatus.CANCELLED.value for f in flights)
    hours = (earliest - now).total_seconds() / 3600
    if not airline_cancelled and hours <= 0:
        raise BookingError(409, "This booking can no longer be cancelled because the flight has departed")
    if airline_cancelled:
        pct, rule = 100, "Flight cancelled by the airline: full refund"
    elif hours >= 72:
        pct, rule = 90, "More than 72 hours before departure: 90% refund (10% service fee)"
    elif hours >= 24:
        pct, rule = 50, "24-72 hours before departure: 50% refund"
    else:
        pct, rule = 0, "Less than 24 hours before departure: non-refundable"
    amount = Decimal(b.total_amount)
    refund = money(amount * Decimal(pct) / 100)
    return {
        "refundable_percent": pct,
        "refund_amount": float(refund),
        "fee": float(amount - refund),
        "currency": b.currency,
        "rule": rule,
        "hours_to_departure": round(hours, 1),
    }


def quote_hotel_refund(b: HotelBooking, now: datetime | None = None) -> dict:
    now = now or _now()
    if b.status == BookingStatus.CANCELLED.value:
        raise BookingError(409, "Booking is already cancelled")
    checkin = hotel_checkin_dt(b)
    hours = (checkin - now).total_seconds() / 3600
    if hours <= 0:
        raise BookingError(409, "The stay has already started and can no longer be cancelled online")
    amount = Decimal(b.total_amount)
    nights = max(1, (b.check_out - b.check_in).days)
    free = b.hotel.free_cancellation_hours
    if hours >= free:
        refund, pct, rule = amount, 100, f"Free cancellation (more than {free} hours before check-in)"
    else:
        first_night = money(amount / nights)
        refund = max(Decimal(0), amount - first_night)
        pct = int(refund / amount * 100) if amount else 0
        rule = f"Within {free} hours of check-in: first night charged"
    return {
        "refundable_percent": pct,
        "refund_amount": float(money(refund)),
        "fee": float(amount - money(refund)),
        "currency": b.currency,
        "rule": rule,
        "hours_to_check_in": round(hours, 1),
    }


# ----------------------------------------------------------------------------- cancellation
async def _apply_refund(db: AsyncSession, booking_type: str, booking_id: int, refund: Decimal) -> None:
    payment = await db.scalar(
        select(Payment).where(
            Payment.booking_type == booking_type,
            Payment.booking_id == booking_id,
            Payment.status.in_([PaymentStatus.SUCCEEDED.value, PaymentStatus.PARTIALLY_REFUNDED.value]),
        )
    )
    if payment is None or refund <= 0:
        return
    payment.refunded_amount = refund
    payment.status = (
        PaymentStatus.REFUNDED.value if refund >= payment.amount else PaymentStatus.PARTIALLY_REFUNDED.value
    )


async def cancel_flight_booking(db: AsyncSession, b: FlightBooking) -> dict:
    quote = quote_flight_refund(b)
    seat_ids = [p.seat_id for p in b.passengers]
    await db.execute(
        update(FlightSeat)
        .where(FlightSeat.id.in_(seat_ids))
        .values(is_booked=False, locked_until=None, locked_by_user_id=None)
    )
    b.status = BookingStatus.CANCELLED.value
    b.refund_amount = Decimal(str(quote["refund_amount"]))
    b.cancelled_at = _now()
    await _apply_refund(db, "FLIGHT", b.id, b.refund_amount)
    db.add(
        Notification(
            user_id=b.user_id,
            trip_id=b.trip_id,
            kind="CANCELLATION",
            title=f"Booking {b.pnr} cancelled",
            message=f"Refund of {b.currency} {quote['refund_amount']:.2f} will be returned to your original payment method.",
        )
    )
    await db.commit()
    return quote


async def cancel_hotel_booking(db: AsyncSession, b: HotelBooking) -> dict:
    quote = quote_hotel_refund(b)
    b.status = BookingStatus.CANCELLED.value  # frees inventory: availability only counts CONFIRMED bookings
    b.refund_amount = Decimal(str(quote["refund_amount"]))
    b.cancelled_at = _now()
    await _apply_refund(db, "HOTEL", b.id, b.refund_amount)
    db.add(
        Notification(
            user_id=b.user_id,
            trip_id=b.trip_id,
            kind="CANCELLATION",
            title=f"Hotel booking {b.confirmation_code} cancelled",
            message=f"Refund of {b.currency} {quote['refund_amount']:.2f} will be returned to your original payment method.",
        )
    )
    await db.commit()
    return quote


# ----------------------------------------------------------------------------- modifications
async def change_seat(db: AsyncSession, b: FlightBooking, passenger_row_id: int, new_seat_id: int, lock_guard) -> dict:
    if b.status != BookingStatus.CONFIRMED.value:
        raise BookingError(409, "Only confirmed bookings can be modified")
    row = next((p for p in b.passengers if p.id == passenger_row_id), None)
    if row is None:
        raise BookingError(404, "Passenger not found on this booking")
    if row.flight.departure_time - _now() < timedelta(hours=2):
        raise BookingError(409, "Seat changes close 2 hours before departure")
    old_seat = row.seat
    async with lock_guard(f"seat:{new_seat_id}", f"seat:{old_seat.id}"):
        new_seat = await db.get(FlightSeat, new_seat_id)
        if new_seat is None or new_seat.flight_id != row.flight_id:
            raise BookingError(400, "Seat does not belong to this flight")
        if new_seat.cabin_class != old_seat.cabin_class or new_seat.price_modifier != old_seat.price_modifier:
            raise BookingError(409, "Seat changes are limited to seats with the same cabin class and fare")
        now = _now()
        if new_seat.is_booked or (new_seat.locked_until and new_seat.locked_until > now):
            raise BookingError(409, "That seat is no longer available")
        new_seat.is_booked = True
        old_seat.is_booked = False
        row.seat_id = new_seat.id
        await db.commit()
    return {"passenger_row_id": row.id, "seat_number": new_seat.seat_number}
