"""iCalendar (.ics) export for a trip."""

from datetime import date, datetime, timedelta, timezone

from ..models import BookingStatus, Trip


def _esc(text: str) -> str:
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold(line: str) -> list[str]:
    raw = line.encode()
    if len(raw) <= 75:
        return [line]
    out, current = [], b""
    for ch in line:
        enc = ch.encode()
        limit = 75 if not out else 74
        if len(current) + len(enc) > limit:
            out.append(current.decode())
            current = b""
        current += enc
    out.append(current.decode())
    return [out[0], *(" " + part for part in out[1:])]


def _utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _d(d: date) -> str:
    return d.strftime("%Y%m%d")


def build_ics(trip: Trip, public: bool = False) -> str:
    stamp = _utc(datetime.now(timezone.utc))
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//SkyStay Travel//Itinerary//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{_esc(trip.title)}",
    ]

    def add(event: list[str]) -> None:
        for raw in ["BEGIN:VEVENT", *event, "END:VEVENT"]:
            lines.extend(_fold(raw))

    for fb in trip.flight_bookings:
        cancelled = fb.status == BookingStatus.CANCELLED.value
        flights = {p.flight_id: p.flight for p in fb.passengers}
        for f in sorted(flights.values(), key=lambda x: x.departure_time):
            delay = timedelta(minutes=f.delay_minutes or 0)
            status = "CANCELLED" if cancelled or f.status == "CANCELLED" else "CONFIRMED"
            desc = [f"{f.airline.name} {f.flight_number}", f"Status: {f.status.replace('_', ' ')}"]
            if f.delay_minutes:
                desc.append(f"Delayed {f.delay_minutes} min")
            if f.gate:
                desc.append(f"Gate {f.gate}")
            if not public:
                desc.append(f"PNR {fb.pnr}")
            add(
                [
                    f"UID:flight-{f.id}-{fb.id}@skystay.travel",
                    f"DTSTAMP:{stamp}",
                    f"DTSTART:{_utc(f.departure_time + delay)}",
                    f"DTEND:{_utc(f.arrival_time + delay)}",
                    f"SUMMARY:{_esc(f'Flight {f.flight_number} {f.origin_code} → {f.dest_code}')}",
                    f"LOCATION:{_esc(f'{f.origin.name} ({f.origin_code})')}",
                    f"DESCRIPTION:{_esc(chr(10).join(desc))}",
                    f"STATUS:{status}",
                    "BEGIN:VALARM",
                    "ACTION:DISPLAY",
                    f"DESCRIPTION:{_esc(f'Flight {f.flight_number} departs in 3 hours')}",
                    "TRIGGER:-PT3H",
                    "END:VALARM",
                ]
            )
    for hb in trip.hotel_bookings:
        cancelled = hb.status == BookingStatus.CANCELLED.value
        desc = [f"{hb.room.room_type} x{hb.rooms_count}", f"Check-in from 14:00, check-out by 11:00 ({hb.hotel.timezone})"]
        if not public:
            desc.append(f"Confirmation {hb.confirmation_code}")
        add(
            [
                f"UID:hotel-{hb.id}@skystay.travel",
                f"DTSTAMP:{stamp}",
                f"DTSTART;VALUE=DATE:{_d(hb.check_in)}",
                f"DTEND;VALUE=DATE:{_d(hb.check_out)}",
                f"SUMMARY:{_esc(f'Stay: {hb.hotel.name}')}",
                f"LOCATION:{_esc(f'{hb.hotel.address}, {hb.hotel.city}')}",
                f"DESCRIPTION:{_esc(chr(10).join(desc))}",
                f"STATUS:{'CANCELLED' if cancelled else 'CONFIRMED'}",
                "TRANSP:TRANSPARENT",
            ]
        )
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"
