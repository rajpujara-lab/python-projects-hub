from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..deps import get_current_user
from ..models import FlightBooking, HotelBooking, User
from ..schemas import SeatChangeIn
from ..services import bookings as svc
from ..services.locks import get_lock_manager
from ..services.pdf import flight_eticket_pdf, hotel_voucher_pdf

router = APIRouter(prefix="/api/bookings", tags=["bookings"])


async def _flight_booking(db: AsyncSession, user: User, booking_id: int) -> FlightBooking:
    b = await db.get(FlightBooking, booking_id)
    if b is None or (b.user_id != user.id and user.role != "ADMIN"):
        raise HTTPException(404, "Flight booking not found")
    return b


async def _hotel_booking(db: AsyncSession, user: User, booking_id: int) -> HotelBooking:
    b = await db.get(HotelBooking, booking_id)
    if b is None or (b.user_id != user.id and user.role != "ADMIN"):
        raise HTTPException(404, "Hotel booking not found")
    return b


@router.get("")
async def my_bookings(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    flights = (
        await db.scalars(select(FlightBooking).where(FlightBooking.user_id == user.id).order_by(FlightBooking.created_at.desc()))
    ).unique().all()
    hotels = (
        await db.scalars(select(HotelBooking).where(HotelBooking.user_id == user.id).order_by(HotelBooking.created_at.desc()))
    ).unique().all()
    return {
        "flights": [svc.flight_booking_dict(b) for b in flights],
        "hotels": [svc.hotel_booking_dict(b) for b in hotels],
    }


@router.get("/pnr/{pnr}")
async def by_pnr(pnr: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    b = await db.scalar(select(FlightBooking).where(FlightBooking.pnr == pnr.upper()))
    if b is None or (b.user_id != user.id and user.role != "ADMIN"):
        raise HTTPException(404, "PNR not found")
    return svc.flight_booking_dict(b)


# ---- flights --------------------------------------------------------------------
@router.get("/flights/{booking_id}")
async def get_flight_booking(booking_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return svc.flight_booking_dict(await _flight_booking(db, user, booking_id))


@router.get("/flights/{booking_id}/cancel-quote")
async def flight_cancel_quote(booking_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return svc.quote_flight_refund(await _flight_booking(db, user, booking_id))


@router.post("/flights/{booking_id}/cancel")
async def cancel_flight(booking_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    b = await _flight_booking(db, user, booking_id)
    quote = await svc.cancel_flight_booking(db, b)
    return {"status": b.status, "refund": quote}


@router.post("/flights/{booking_id}/change-seat")
async def change_seat(
    booking_id: int, data: SeatChangeIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    b = await _flight_booking(db, user, booking_id)
    return await svc.change_seat(db, b, data.passenger_row_id, data.seat_id, get_lock_manager().guard)


@router.get("/flights/{booking_id}/eticket.pdf")
async def eticket(booking_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    b = await _flight_booking(db, user, booking_id)
    return Response(
        flight_eticket_pdf(b),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="eticket-{b.pnr}.pdf"'},
    )


# ---- hotels ---------------------------------------------------------------------
@router.get("/hotels/{booking_id}")
async def get_hotel_booking(booking_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return svc.hotel_booking_dict(await _hotel_booking(db, user, booking_id))


@router.get("/hotels/{booking_id}/cancel-quote")
async def hotel_cancel_quote(booking_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return svc.quote_hotel_refund(await _hotel_booking(db, user, booking_id))


@router.post("/hotels/{booking_id}/cancel")
async def cancel_hotel(booking_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    b = await _hotel_booking(db, user, booking_id)
    quote = await svc.cancel_hotel_booking(db, b)
    return {"status": b.status, "refund": quote}


@router.get("/hotels/{booking_id}/voucher.pdf")
async def voucher(booking_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    b = await _hotel_booking(db, user, booking_id)
    return Response(
        hotel_voucher_pdf(b),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="voucher-{b.confirmation_code}.pdf"'},
    )
