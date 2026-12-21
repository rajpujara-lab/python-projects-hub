"""Dict serializers shared by routers and services (keeps timezone handling in one place)."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from ..models import Flight, Hotel, HotelRoom


def to_local(dt: datetime, tz_name: str) -> datetime:
    return dt.astimezone(ZoneInfo(tz_name))


def airport_dict(a) -> dict:
    return {"code": a.code, "name": a.name, "city": a.city, "country": a.country, "timezone": a.timezone}


def flight_dict(f: Flight, availability: dict | None = None) -> dict:
    delay = timedelta(minutes=f.delay_minutes or 0)
    dep_est = f.departure_time + delay
    arr_est = f.arrival_time + delay
    d = {
        "id": f.id,
        "flight_number": f.flight_number,
        "airline": {"code": f.airline.code, "name": f.airline.name},
        "origin": airport_dict(f.origin),
        "destination": airport_dict(f.destination),
        "departure_time": f.departure_time,
        "arrival_time": f.arrival_time,
        "departure_local": to_local(f.departure_time, f.origin.timezone).isoformat(),
        "arrival_local": to_local(f.arrival_time, f.destination.timezone).isoformat(),
        "estimated_departure": dep_est,
        "estimated_arrival": arr_est,
        "estimated_departure_local": to_local(dep_est, f.origin.timezone).isoformat(),
        "estimated_arrival_local": to_local(arr_est, f.destination.timezone).isoformat(),
        "duration_minutes": int((f.arrival_time - f.departure_time).total_seconds() // 60),
        "base_price": float(f.base_price),
        "status": f.status,
        "gate": f.gate,
        "delay_minutes": f.delay_minutes or 0,
        "aircraft": f.aircraft,
        "layout": f.layout,
    }
    if availability is not None:
        d["seats_available"] = availability["available"]
        d["seats_total"] = availability["total"]
        d["cabins_available"] = availability["cabins"]
    return d


def room_dict(r: HotelRoom, available: int | None = None) -> dict:
    d = {
        "id": r.id,
        "hotel_id": r.hotel_id,
        "room_type": r.room_type,
        "price_per_night": float(r.price_per_night),
        "total_inventory": r.total_inventory,
        "max_guests": r.max_guests,
        "bed_type": r.bed_type,
        "description": r.description,
    }
    if available is not None:
        d["available"] = available
    return d


def hotel_dict(h: Hotel, with_rooms: bool = True) -> dict:
    d = {
        "id": h.id,
        "name": h.name,
        "city": h.city,
        "country": h.country,
        "address": h.address,
        "star_rating": h.star_rating,
        "amenities": h.amenities_json or [],
        "timezone": h.timezone,
        "description": h.description,
        "image_url": h.image_url,
        "tax_rate": float(h.tax_rate),
        "free_cancellation_hours": h.free_cancellation_hours,
        "cancellation_policy": cancellation_policy_text(h.free_cancellation_hours),
    }
    if with_rooms:
        d["rooms"] = [room_dict(r) for r in h.rooms]
    return d


def cancellation_policy_text(free_hours: int) -> str:
    return (
        f"Free cancellation up to {free_hours} hours before check-in. "
        f"After that, the first night is charged. No refund once the stay has started."
    )
