"""Checkout: temporary inventory holds, idempotent payment and booking creation."""

import secrets
import string
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from fastapi.encoders import jsonable_encoder
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..models import (
    BookingStatus,
    CheckoutSession,
    CheckoutStatus,
    Flight,
    FlightBooking,
    FlightBookingPassenger,
    FlightSeat,
    FlightStatus,
    Hotel,
    HotelBooking,
    HotelRoom,
    Notification,
    Payment,
    PaymentStatus,
    RoomHold,
    Trip,
    User,
)
from ..schemas import HoldIn, PaymentIn
from . import payments as gateway
from .availability import (
    InventoryError,
    flight_availability,
    hold_seats,
    load_factor,
    release_seats,
    room_availability,
)
from .locks import LockTimeout, get_lock_manager
from .pricing import FLIGHT_TAX_RATE, convert, demand_multiplier, fare_usd, hotel_quote_usd, money, nights_between
from .serializers import flight_dict, hotel_dict

PNR_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I to avoid transcription errors
settings = get_settings()


class CheckoutError(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ----------------------------------------------------------------------------- hold lifecycle
def _seat_ids(session: CheckoutSession) -> list[int]:
    return [s["seat_id"] for seg in session.payload_json.get("segments_detail", []) for s in seg["seats"]]


async def release_session(db: AsyncSession, session: CheckoutSession, new_status: CheckoutStatus) -> None:
    await release_seats(db, session.user_id, _seat_ids(session))
    await db.execute(delete(RoomHold).where(RoomHold.session_id == session.id))
    session.status = new_status.value


async def expire_stale(db: AsyncSession) -> int:
    """Releases holds whose 10 minutes elapsed. Run by the scheduler and lazily on access."""
    now = _now()
    stale = (
        await db.scalars(
            select(CheckoutSession).where(
                CheckoutSession.status == CheckoutStatus.HELD.value, CheckoutSession.expires_at <= now
            )
        )
    ).all()
    for s in stale:
        await release_session(db, s, CheckoutStatus.EXPIRED)
    await db.execute(
        update(FlightSeat)
        .where(FlightSeat.locked_until.is_not(None), FlightSeat.locked_until <= now, FlightSeat.is_booked.is_(False))
        .values(locked_until=None, locked_by_user_id=None)
    )
    await db.execute(delete(RoomHold).where(RoomHold.expires_at <= now))
    await db.commit()
    return len(stale)


def session_dict(s: CheckoutSession) -> dict:
    remaining = max(0, int((s.expires_at - _now()).total_seconds())) if s.status == CheckoutStatus.HELD.value else 0
    p = s.payload_json
    return {
        "id": s.id,
        "status": s.status,
        "currency": s.currency,
        "total_amount": float(s.total_amount),
        "expires_at": s.expires_at,
        "seconds_remaining": remaining,
        "passengers": p.get("passengers", []),
        "segments": p.get("segments_detail", []),
        "hotel": p.get("hotel_detail"),
        "pricing": p.get("pricing"),
        "trip_id": s.trip_id,
        "result": s.result_json,
    }


async def get_session(db: AsyncSession, user: User, session_id: str) -> CheckoutSession:
    s = await db.get(CheckoutSession, session_id)
    if s is None or s.user_id != user.id:
        raise CheckoutError(404, "Checkout session not found")
    if s.status == CheckoutStatus.HELD.value and s.expires_at <= _now():
        await release_session(db, s, CheckoutStatus.EXPIRED)
        await db.commit()
    return s


async def release_by_user(db: AsyncSession, user: User, session_id: str) -> CheckoutSession:
    s = await get_session(db, user, session_id)
    if s.status == CheckoutStatus.HELD.value:
        await release_session(db, s, CheckoutStatus.RELEASED)
        await db.commit()
    return s


# ----------------------------------------------------------------------------- create hold
async def _resolve_trip(db: AsyncSession, user: User, data: HoldIn) -> int | None:
    if data.trip_id is not None:
        trip = await db.get(Trip, data.trip_id)
        if trip is None or trip.user_id != user.id:
            raise CheckoutError(404, "Trip not found")
        return trip.id
    if data.pnr:
        booking = await db.scalar(
            select(FlightBooking).where(FlightBooking.pnr == data.pnr.upper(), FlightBooking.user_id == user.id)
        )
        if booking is None:
            raise CheckoutError(404, f"PNR {data.pnr.upper()} not found on your account")
        return booking.trip_id
    return None


async def create_hold(db: AsyncSession, user: User, data: HoldIn) -> CheckoutSession:
    await expire_stale(db)
    for prev in (
        await db.scalars(
            select(CheckoutSession).where(
                CheckoutSession.user_id == user.id, CheckoutSession.status == CheckoutStatus.HELD.value
            )
        )
    ).all():
        await release_session(db, prev, CheckoutStatus.RELEASED)
    await db.commit()

    trip_id = await _resolve_trip(db, user, data)
    now = _now()
    expires = now + timedelta(minutes=settings.hold_minutes)
    currency = data.currency

    # ---- flights
    segments_detail: list[dict] = []
    all_seat_ids: list[int] = []
    fares_usd = Decimal(0)
    seen_flights: set[int] = set()
    for seg in data.segments:
        if seg.flight_id in seen_flights:
            raise CheckoutError(400, "The same flight was added twice")
        seen_flights.add(seg.flight_id)
        flight = await db.get(Flight, seg.flight_id)
        if flight is None:
            raise CheckoutError(404, f"Flight {seg.flight_id} not found")
        if flight.status == FlightStatus.CANCELLED.value:
            raise CheckoutError(409, f"Flight {flight.flight_number} has been cancelled")
        if flight.departure_time <= now + timedelta(hours=1):
            raise CheckoutError(409, f"Flight {flight.flight_number} is no longer bookable")
        seats = (
            await db.scalars(
                select(FlightSeat).where(FlightSeat.id.in_(seg.seat_ids), FlightSeat.flight_id == flight.id)
            )
        ).all()
        if len(seats) != len(set(seg.seat_ids)):
            raise CheckoutError(400, f"A selected seat does not belong to flight {flight.flight_number}")
        by_id = {s.id: s for s in seats}
        availability = await flight_availability(db, [flight.id])
        demand = demand_multiplier(flight.departure_time, load_factor(availability.get(flight.id)))
        seat_rows = []
        for idx, seat_id in enumerate(seg.seat_ids):
            seat = by_id[seat_id]
            fare = fare_usd(flight.base_price, seat.price_modifier, demand)
            fares_usd += fare
            seat_rows.append(
                {
                    "seat_id": seat.id,
                    "seat_number": seat.seat_number,
                    "cabin_class": seat.cabin_class,
                    "is_extra_legroom": seat.is_extra_legroom,
                    "passenger": data.passengers[idx].full_name,
                    "fare": float(convert(fare, currency)),
                }
            )
            all_seat_ids.append(seat.id)
        segments_detail.append({"flight": jsonable_encoder(flight_dict(flight)), "seats": seat_rows})

    flight_fares = convert(fares_usd, currency)
    flight_taxes = convert(fares_usd * FLIGHT_TAX_RATE, currency)
    flights_total = flight_fares + flight_taxes

    # ---- hotel
    hotel_detail = None
    hotel_total = Decimal(0)
    hotel_pricing = None
    room = hotel = None
    if data.hotel:
        h = data.hotel
        room = await db.get(HotelRoom, h.room_id)
        hotel = await db.get(Hotel, room.hotel_id) if room else None
        if room is None or hotel is None or not hotel.is_active:
            raise CheckoutError(404, "Room not found")
        if h.guests > room.max_guests * h.rooms_count:
            raise CheckoutError(400, f"This room type sleeps at most {room.max_guests} guests per room")
        nights = nights_between(h.check_in, h.check_out)
        q = hotel_quote_usd(room.price_per_night, nights, h.rooms_count, hotel.tax_rate)
        hotel_pricing = {
            "nightly_rate": float(convert(q["nightly_rate"], currency)),
            "nights": nights,
            "rooms": h.rooms_count,
            "subtotal": float(convert(q["subtotal"], currency)),
            "discount": float(convert(q["discount"], currency)),
            "taxes": float(convert(q["taxes"], currency)),
        }
        hotel_total = (
            Decimal(str(hotel_pricing["subtotal"]))
            - Decimal(str(hotel_pricing["discount"]))
            + Decimal(str(hotel_pricing["taxes"]))
        )
        hotel_detail = {
            "hotel": jsonable_encoder(hotel_dict(hotel, with_rooms=False)),
            "room": {"id": room.id, "room_type": room.room_type, "bed_type": room.bed_type},
            "check_in": h.check_in.isoformat(),
            "check_out": h.check_out.isoformat(),
            "rooms_count": h.rooms_count,
            "guests": h.guests,
            "guest_name": h.guest_name,
        }

    total = money(flights_total + hotel_total)
    pricing = {
        "currency": currency,
        "flight_fares": float(flight_fares),
        "flight_taxes": float(flight_taxes),
        "flights_total": float(flights_total),
        "hotel": hotel_pricing,
        "hotel_total": float(hotel_total),
        "total": float(total),
    }

    # ---- lock + hold (check-then-write serialised per seat / room)
    keys = [f"seat:{i}" for i in all_seat_ids] + ([f"room:{room.id}"] if room else [])
    try:
        async with get_lock_manager().guard(*keys):
            try:
                if all_seat_ids:
                    await hold_seats(db, user.id, all_seat_ids, expires)
                if room and data.hotel:
                    h = data.hotel
                    free = (await room_availability(db, [room], h.check_in, h.check_out))[room.id]
                    if free < h.rooms_count:
                        raise InventoryError(
                            f"Only {free} '{room.room_type}' room(s) left for those dates" if free else "No rooms left for those dates"
                        )
            except InventoryError as exc:
                await db.rollback()
                raise CheckoutError(409, str(exc)) from exc
            session = CheckoutSession(
                user_id=user.id,
                status=CheckoutStatus.HELD.value,
                currency=currency,
                total_amount=total,
                expires_at=expires,
                trip_id=trip_id,
                payload_json={
                    "passengers": [p.model_dump(mode="json") for p in data.passengers],
                    "segments": [s.model_dump() for s in data.segments],
                    "segments_detail": segments_detail,
                    "hotel": data.hotel.model_dump(mode="json") if data.hotel else None,
                    "hotel_detail": hotel_detail,
                    "pricing": pricing,
                    "trip_title": data.trip_title,
                },
            )
            db.add(session)
            await db.flush()
            if room and data.hotel:
                db.add(
                    RoomHold(
                        session_id=session.id,
                        room_id=room.id,
                        check_in=data.hotel.check_in,
                        check_out=data.hotel.check_out,
                        rooms_count=data.hotel.rooms_count,
                        expires_at=expires,
                    )
                )
            await db.commit()
    except LockTimeout as exc:
        raise CheckoutError(503, "System busy, please retry") from exc
    return session


# ----------------------------------------------------------------------------- payment
async def _unique_pnr(db: AsyncSession) -> str:
    for _ in range(20):
        pnr = "".join(secrets.choice(PNR_ALPHABET) for _ in range(6))
        if not await db.scalar(select(FlightBooking.id).where(FlightBooking.pnr == pnr)):
            return pnr
    raise CheckoutError(500, "Could not allocate a PNR")


async def _unique_ticket(db: AsyncSession, airline_code: str, used: set[str]) -> str:
    prefix = 100 + sum(ord(c) for c in airline_code) % 900
    for _ in range(20):
        number = f"{prefix}{secrets.randbelow(10**10):010d}"
        if number not in used and not await db.scalar(
            select(FlightBookingPassenger.id).where(FlightBookingPassenger.ticket_number == number)
        ):
            used.add(number)
            return number
    raise CheckoutError(500, "Could not allocate a ticket number")


async def pay(db: AsyncSession, user: User, session_id: str, data: PaymentIn) -> dict:
    session = await get_session(db, user, session_id)
    try:
        async with get_lock_manager().guard(f"pay:{session.id}"):
            await db.refresh(session)
            return await _pay_locked(db, user, session, data)
    except LockTimeout as exc:
        raise CheckoutError(503, "System busy, please retry") from exc


async def _pay_locked(db: AsyncSession, user: User, session: CheckoutSession, data: PaymentIn) -> dict:
    key = data.idempotency_key
    # idempotent replays
    if session.status == CheckoutStatus.COMPLETED.value:
        if session.idempotency_key == key and session.result_json:
            return {**session.result_json, "idempotent_replay": True}
        raise CheckoutError(409, "This checkout has already been paid")
    failed = await db.scalar(select(Payment).where(Payment.idempotency_key == key))
    if failed is not None:
        if failed.checkout_id == session.id and failed.status == PaymentStatus.FAILED.value:
            raise CheckoutError(402, failed.failure_reason or "Payment failed")
        raise CheckoutError(409, "Idempotency key already used for a different request")
    if session.status != CheckoutStatus.HELD.value:
        raise CheckoutError(410, "This checkout has expired. Your selection was released; please search again.")

    payload = session.payload_json
    amount = Decimal(session.total_amount)
    result = await gateway.charge(data, amount, session.currency)
    if not result.ok:
        db.add(
            Payment(
                booking_type="CHECKOUT",
                idempotency_key=key,
                amount=amount,
                currency=session.currency,
                status=PaymentStatus.FAILED.value,
                transaction_ref=result.transaction_ref,
                method=result.method,
                failure_reason=result.reason,
                checkout_id=session.id,
            )
        )
        await db.commit()
        raise CheckoutError(402, result.reason or "Payment failed")

    # re-validate inventory right before committing money to bookings
    now = _now()
    if session.expires_at <= now:
        await release_session(db, session, CheckoutStatus.EXPIRED)
        await db.commit()
        raise CheckoutError(410, "Checkout expired while processing the payment; no charge was made")

    seat_ids = _seat_ids(session)
    seats = (await db.scalars(select(FlightSeat).where(FlightSeat.id.in_(seat_ids)))).all() if seat_ids else []
    for seat in seats:
        if seat.is_booked or seat.locked_by_user_id != user.id or not seat.locked_until or seat.locked_until <= now:
            raise CheckoutError(409, f"Seat {seat.seat_number} is no longer held for you")
    seat_by_id = {s.id: s for s in seats}

    hotel_input = payload.get("hotel")
    room = None
    if hotel_input:
        room = await db.get(HotelRoom, hotel_input["room_id"])
        ci, co = date.fromisoformat(hotel_input["check_in"]), date.fromisoformat(hotel_input["check_out"])
        free = (await room_availability(db, [room], ci, co, exclude_session_id=session.id))[room.id]
        if free < hotel_input["rooms_count"]:
            raise CheckoutError(409, "The room is no longer available")

    pricing = payload["pricing"]
    trip = await db.get(Trip, session.trip_id) if session.trip_id else None
    if trip is None:
        title = payload.get("trip_title")
        if not title:
            if payload["segments_detail"]:
                first, last = payload["segments_detail"][0]["flight"], payload["segments_detail"][-1]["flight"]
                title = f"{first['origin']['city']} → {last['destination']['city']}"
            else:
                title = f"Stay in {payload['hotel_detail']['hotel']['city']}"
        trip = Trip(user_id=user.id, title=title)
        db.add(trip)
        await db.flush()

    out: dict = {
        "trip_id": trip.id,
        "currency": session.currency,
        "total_amount": float(amount),
        "transaction_ref": result.transaction_ref,
        "payment_method": result.method,
    }

    if payload["segments_detail"]:
        booking = FlightBooking(
            trip_id=trip.id,
            user_id=user.id,
            pnr=await _unique_pnr(db),
            status=BookingStatus.CONFIRMED.value,
            total_amount=Decimal(str(pricing["flights_total"])),
            currency=session.currency,
            checkout_id=session.id,
        )
        db.add(booking)
        await db.flush()
        used: set[str] = set()
        for seg_input, seg_detail in zip(payload["segments"], payload["segments_detail"]):
            airline = seg_detail["flight"]["airline"]["code"]
            for pax, seat_id in zip(payload["passengers"], seg_input["seat_ids"]):
                db.add(
                    FlightBookingPassenger(
                        booking_id=booking.id,
                        flight_id=seg_input["flight_id"],
                        full_name=pax["full_name"],
                        passport_no=pax.get("passport_no"),
                        dob=_parse_date(pax.get("dob")),
                        nationality=pax.get("nationality"),
                        frequent_flyer_no=pax.get("frequent_flyer_no"),
                        seat_id=seat_id,
                        ticket_number=await _unique_ticket(db, airline, used),
                    )
                )
                seat = seat_by_id[seat_id]
                seat.is_booked = True
                seat.locked_until = None
                seat.locked_by_user_id = None
        db.add(
            Payment(
                booking_type="FLIGHT",
                booking_id=booking.id,
                idempotency_key=f"{key}:FLIGHT",
                amount=booking.total_amount,
                currency=session.currency,
                status=PaymentStatus.SUCCEEDED.value,
                transaction_ref=result.transaction_ref,
                method=result.method,
                checkout_id=session.id,
            )
        )
        out.update(flight_booking_id=booking.id, pnr=booking.pnr)

    if hotel_input and room:
        hb = HotelBooking(
            trip_id=trip.id,
            user_id=user.id,
            hotel_id=room.hotel_id,
            room_id=room.id,
            check_in=ci,
            check_out=co,
            rooms_count=hotel_input["rooms_count"],
            guests=hotel_input["guests"],
            status=BookingStatus.CONFIRMED.value,
            total_amount=Decimal(str(pricing["hotel_total"])),
            tax_amount=Decimal(str(pricing["hotel"]["taxes"])),
            currency=session.currency,
            confirmation_code="HB" + "".join(secrets.choice(PNR_ALPHABET) for _ in range(8)),
            guest_name=(hotel_input.get("guest_name") or (payload["passengers"][0]["full_name"] if payload["passengers"] else user.full_name)),
            checkout_id=session.id,
        )
        db.add(hb)
        await db.flush()
        db.add(
            Payment(
                booking_type="HOTEL",
                booking_id=hb.id,
                idempotency_key=f"{key}:HOTEL",
                amount=hb.total_amount,
                currency=session.currency,
                status=PaymentStatus.SUCCEEDED.value,
                transaction_ref=result.transaction_ref,
                method=result.method,
                checkout_id=session.id,
            )
        )
        out.update(hotel_booking_id=hb.id, confirmation_code=hb.confirmation_code)
        await db.execute(delete(RoomHold).where(RoomHold.session_id == session.id))

    session.status = CheckoutStatus.COMPLETED.value
    session.idempotency_key = key
    session.trip_id = trip.id
    session.result_json = out
    parts = []
    if "pnr" in out:
        parts.append(f"flight PNR {out['pnr']}")
    if "confirmation_code" in out:
        parts.append(f"hotel {out['confirmation_code']}")
    db.add(
        Notification(
            user_id=user.id,
            trip_id=trip.id,
            kind="BOOKING",
            title="Booking confirmed",
            message=f"Your trip '{trip.title}' is confirmed ({', '.join(parts)}).",
        )
    )
    await db.commit()
    return out


def _parse_date(value):
    return date.fromisoformat(value) if value else None
