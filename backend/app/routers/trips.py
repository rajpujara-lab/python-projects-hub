import uuid

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..deps import get_current_user
from ..models import BookingStatus, Notification, Trip, User
from ..schemas import ShareIn, TripCreateIn, TripUpdateIn
from ..services.ics import build_ics
from ..services.itinerary import trip_dict

router = APIRouter(prefix="/api", tags=["trips"])


async def _own_trip(db: AsyncSession, user: User, trip_id: int) -> Trip:
    trip = await db.get(Trip, trip_id)
    if trip is None or (trip.user_id != user.id and user.role != "ADMIN"):
        raise HTTPException(404, "Trip not found")
    return trip


@router.get("/trips")
async def list_trips(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    trips = (await db.scalars(select(Trip).where(Trip.user_id == user.id).order_by(Trip.created_at.desc()))).unique().all()
    items = [trip_dict(t, detail=False) for t in trips]
    far = "9999"
    items.sort(key=lambda t: (t["status"] in ("COMPLETED", "CANCELLED", "EMPTY"), (t["start"].isoformat() if t["start"] else far)))
    return items


@router.post("/trips", status_code=201)
async def create_trip(data: TripCreateIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    trip = Trip(user_id=user.id, title=data.title)
    db.add(trip)
    await db.commit()
    return trip_dict(trip)


@router.get("/trips/{trip_id}")
async def get_trip(trip_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return trip_dict(await _own_trip(db, user, trip_id))


@router.patch("/trips/{trip_id}")
async def rename_trip(
    trip_id: int, data: TripUpdateIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    trip = await _own_trip(db, user, trip_id)
    trip.title = data.title
    await db.commit()
    return trip_dict(trip)


@router.delete("/trips/{trip_id}", status_code=204)
async def delete_trip(trip_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    trip = await _own_trip(db, user, trip_id)
    if any(b.status == BookingStatus.CONFIRMED.value for b in [*trip.flight_bookings, *trip.hotel_bookings]):
        raise HTTPException(409, "Cancel the confirmed bookings before deleting this trip")
    if trip.flight_bookings or trip.hotel_bookings:
        raise HTTPException(409, "Trips with booking history cannot be deleted")
    await db.delete(trip)
    await db.commit()


@router.post("/trips/{trip_id}/share")
async def share_trip(
    trip_id: int, data: ShareIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    trip = await _own_trip(db, user, trip_id)
    trip.is_shared = data.enabled
    if data.regenerate:
        trip.share_token = str(uuid.uuid4())  # invalidates previously shared links
    await db.commit()
    return {"is_shared": trip.is_shared, "share_token": trip.share_token, "share_path": f"/shared/{trip.share_token}"}


@router.get("/trips/{trip_id}/calendar.ics")
async def trip_ics(trip_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    trip = await _own_trip(db, user, trip_id)
    return Response(
        build_ics(trip),
        media_type="text/calendar",
        headers={"Content-Disposition": f'attachment; filename="trip-{trip.id}.ics"'},
    )


# ---- notifications (flight alerts reflected on the dashboard) ------------------------
def _notif(n: Notification) -> dict:
    return {
        "id": n.id,
        "trip_id": n.trip_id,
        "flight_id": n.flight_id,
        "kind": n.kind,
        "title": n.title,
        "message": n.message,
        "is_read": n.is_read,
        "created_at": n.created_at,
    }


@router.get("/notifications")
async def notifications(
    unread_only: bool = False, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    stmt = select(Notification).where(Notification.user_id == user.id).order_by(Notification.created_at.desc(), Notification.id.desc()).limit(50)
    if unread_only:
        stmt = stmt.where(Notification.is_read.is_(False))
    items = (await db.scalars(stmt)).all()
    unread = sum(1 for n in (await db.scalars(select(Notification).where(Notification.user_id == user.id, Notification.is_read.is_(False)))).all())
    return {"unread": unread, "items": [_notif(n) for n in items]}


@router.post("/notifications/read-all", status_code=204)
async def read_all(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await db.execute(update(Notification).where(Notification.user_id == user.id).values(is_read=True))
    await db.commit()


@router.post("/notifications/{notification_id}/read", status_code=204)
async def read_one(notification_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await db.execute(
        update(Notification).where(Notification.id == notification_id, Notification.user_id == user.id).values(is_read=True)
    )
    await db.commit()
