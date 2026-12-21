from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..deps import get_current_user
from ..models import User
from ..schemas import HoldIn, PaymentIn
from ..services import checkout as svc

router = APIRouter(prefix="/api/checkout", tags=["checkout"])


@router.post("/hold", status_code=201)
async def hold(data: HoldIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Locks the chosen seats/rooms for HOLD_MINUTES (default 10) and returns the priced checkout session."""
    session = await svc.create_hold(db, user, data)
    return svc.session_dict(session)


@router.get("/{session_id}")
async def get_checkout(session_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return svc.session_dict(await svc.get_session(db, user, session_id))


@router.post("/{session_id}/release")
async def release(session_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return svc.session_dict(await svc.release_by_user(db, user, session_id))


@router.post("/{session_id}/pay")
async def pay(
    session_id: str, data: PaymentIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    return await svc.pay(db, user, session_id, data)
