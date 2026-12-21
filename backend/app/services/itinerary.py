"""Unified trip timeline: flights, layovers and hotel milestones in local time zones."""

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from ..models import BookingStatus, FlightBooking, HotelBooking, Trip
from .bookings import (
    flight_booking_dict,
    hotel_booking_dict,
    hotel_checkin_dt,
    hotel_checkout_dt,
)
from .serializers import to_local

LAYOVER_MAX = timedelta(hours=24)


def _event(kind: str, at: datetime, tz: str, title: str, subtitle: str = "", **extra) -> dict:
    return {
        "kind": kind,
        "at_utc": at.astimezone(timezone.utc),
        "local_time": to_local(at, tz).isoformat(),
        "timezone": tz,
        "title": title,
        "subtitle": subtitle,
        **extra,
    }


def _flights_of(booking: FlightBooking) -> list:
    unique = {p.flight_id: p.flight for p in booking.passengers}
    return sorted(unique.values(), key=lambda f: f.departure_time)


def build_timeline(trip: Trip, public: bool = False) -> list[dict]:
    events: list[dict] = []
    for fb in trip.flight_bookings:
        cancelled = fb.status == BookingStatus.CANCELLED.value
        flights = _flights_of(fb)
        for f in flights:
            delay = timedelta(minutes=f.delay_minutes or 0)
            route = f"{f.origin_code} → {f.dest_code}"
            common = {
                "flight_id": f.id,
                "booking_status": fb.status,
                "flight_status": f.status,
                "gate": f.gate,
                "delay_minutes": f.delay_minutes or 0,
                "pnr": None if public else fb.pnr,
            }
            events.append(
                _event(
                    "FLIGHT_DEPARTURE",
                    f.departure_time + delay,
                    f.origin.timezone,
                    f"Depart {f.origin.city} ({f.origin_code})",
                    f"{f.airline.name} {f.flight_number} · {route}" + (f" · Gate {f.gate}" if f.gate else ""),
                    scheduled_local=to_local(f.departure_time, f.origin.timezone).isoformat(),
                    **common,
                )
            )
            events.append(
                _event(
                    "FLIGHT_ARRIVAL",
                    f.arrival_time + delay,
                    f.destination.timezone,
                    f"Arrive {f.destination.city} ({f.dest_code})",
                    f"{f.flight_number} · {route}",
                    scheduled_local=to_local(f.arrival_time, f.destination.timezone).isoformat(),
                    **common,
                )
            )
        if not cancelled:
            for a, b in zip(flights, flights[1:]):
                gap = b.departure_time - a.arrival_time
                if a.dest_code == b.origin_code and timedelta(0) < gap < LAYOVER_MAX:
                    minutes = int(gap.total_seconds() // 60)
                    events.append(
                        _event(
                            "LAYOVER",
                            a.arrival_time + timedelta(minutes=a.delay_minutes or 0),
                            a.destination.timezone,
                            f"Layover in {a.destination.city} ({a.dest_code})",
                            f"{minutes // 60}h {minutes % 60:02d}m connection",
                            minutes=minutes,
                            booking_status=fb.status,
                        )
                    )
    for hb in trip.hotel_bookings:
        nights = (hb.check_out - hb.check_in).days
        extra = {"booking_status": hb.status, "hotel_booking_id": None if public else hb.id}
        events.append(
            _event(
                "HOTEL_CHECK_IN",
                hotel_checkin_dt(hb),
                hb.hotel.timezone,
                f"Check in · {hb.hotel.name}",
                f"{hb.room.room_type} · {nights} night{'s' if nights != 1 else ''} · {hb.hotel.city}",
                **extra,
            )
        )
        events.append(
            _event(
                "HOTEL_CHECK_OUT",
                hotel_checkout_dt(hb),
                hb.hotel.timezone,
                f"Check out · {hb.hotel.name}",
                hb.hotel.address,
                **extra,
            )
        )
    order = {"FLIGHT_ARRIVAL": 0, "LAYOVER": 1, "HOTEL_CHECK_OUT": 2, "HOTEL_CHECK_IN": 3, "FLIGHT_DEPARTURE": 4}
    events.sort(key=lambda e: (e["at_utc"], order[e["kind"]]))
    return events


def trip_status(trip: Trip, events: list[dict], now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    active = [e for e in events if e["booking_status"] != BookingStatus.CANCELLED.value]
    if not active:
        return "CANCELLED" if events else "EMPTY"
    if now < active[0]["at_utc"]:
        return "UPCOMING"
    if now > active[-1]["at_utc"]:
        return "COMPLETED"
    return "IN_PROGRESS"


def trip_dict(trip: Trip, public: bool = False, detail: bool = True) -> dict:
    events = build_timeline(trip, public=public)
    active = [e for e in events if e["booking_status"] != BookingStatus.CANCELLED.value]
    d = {
        "id": None if public else trip.id,
        "title": trip.title,
        "status": trip_status(trip, events),
        "start": active[0]["at_utc"] if active else None,
        "end": active[-1]["at_utc"] if active else None,
        "start_local": active[0]["local_time"] if active else None,
        "end_local": active[-1]["local_time"] if active else None,
        "flight_count": sum(1 for e in active if e["kind"] == "FLIGHT_DEPARTURE"),
        "hotel_count": sum(1 for e in active if e["kind"] == "HOTEL_CHECK_IN"),
        "is_shared": trip.is_shared,
        "created_at": trip.created_at,
    }
    if not public:
        d["share_token"] = trip.share_token
    if detail:
        d["timeline"] = events
        d["flight_bookings"] = [flight_booking_dict(b, public=public) for b in trip.flight_bookings]
        d["hotel_bookings"] = [hotel_booking_dict(b, public=public) for b in trip.hotel_bookings]
        alerts = [
            e for e in active
            if e["kind"] == "FLIGHT_DEPARTURE" and e["flight_status"] != "ON_TIME" and e["at_utc"] > datetime.now(timezone.utc) - timedelta(hours=6)
        ]
        d["alerts"] = [
            {"flight_id": e["flight_id"], "status": e["flight_status"], "message": f"{e['subtitle']} — {e['flight_status'].replace('_', ' ').title()}"}
            for e in alerts
        ]
    return d
