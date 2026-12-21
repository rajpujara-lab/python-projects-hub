import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..deps import get_current_user
from ..models import Role, TravelerProfile, User
from ..schemas import LoginIn, RefreshIn, RegisterIn, TokenPair, TravelerIn, TravelerOut, UserOut
from ..security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)

router = APIRouter(prefix="/api", tags=["auth"])


def _tokens(user: User) -> TokenPair:
    return TokenPair(access_token=create_access_token(user.id), refresh_token=create_refresh_token(user.id))


@router.post("/auth/register", response_model=TokenPair, status_code=status.HTTP_201_CREATED)
async def register(data: RegisterIn, db: AsyncSession = Depends(get_db)):
    email = data.email.lower()
    if await db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Email is already registered")
    user = User(email=email, password_hash=hash_password(data.password), full_name=data.full_name, role=Role.TRAVELER.value)
    user.profiles.append(TravelerProfile(full_name=data.full_name, is_primary=True))
    db.add(user)
    await db.commit()
    return _tokens(user)


@router.post("/auth/login", response_model=TokenPair)
async def login(data: LoginIn, db: AsyncSession = Depends(get_db)):
    user = await db.scalar(select(User).where(User.email == data.email.lower()))
    if user is None or not verify_password(data.password, user.password_hash) or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect email or password")
    return _tokens(user)


@router.post("/auth/refresh", response_model=TokenPair)
async def refresh(data: RefreshIn, db: AsyncSession = Depends(get_db)):
    try:
        user_id = decode_token(data.refresh_token, "refresh")
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired refresh token")
    user = await db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User not found")
    return _tokens(user)


@router.get("/auth/me", response_model=UserOut)
async def me(user: User = Depends(get_current_user)):
    return user


# ---- Traveler Vault ----------------------------------------------------------
@router.get("/travelers", response_model=list[TravelerOut])
async def list_travelers(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    rows = await db.scalars(
        select(TravelerProfile)
        .where(TravelerProfile.user_id == user.id)
        .order_by(TravelerProfile.is_primary.desc(), TravelerProfile.id)
    )
    return rows.all()


async def _own_profile(db: AsyncSession, user: User, profile_id: int) -> TravelerProfile:
    p = await db.get(TravelerProfile, profile_id)
    if p is None or p.user_id != user.id:
        raise HTTPException(404, "Traveler not found")
    return p


async def _clear_primary(db: AsyncSession, user: User, keep_id: int | None = None) -> None:
    stmt = update(TravelerProfile).where(TravelerProfile.user_id == user.id).values(is_primary=False)
    if keep_id is not None:
        stmt = stmt.where(TravelerProfile.id != keep_id)
    await db.execute(stmt)


@router.post("/travelers", response_model=TravelerOut, status_code=201)
async def create_traveler(data: TravelerIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    profile = TravelerProfile(user_id=user.id, **data.model_dump())
    db.add(profile)
    await db.flush()
    if profile.is_primary:
        await _clear_primary(db, user, profile.id)
    await db.commit()
    return profile


@router.put("/travelers/{profile_id}", response_model=TravelerOut)
async def update_traveler(
    profile_id: int, data: TravelerIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    profile = await _own_profile(db, user, profile_id)
    for k, v in data.model_dump().items():
        setattr(profile, k, v)
    if profile.is_primary:
        await _clear_primary(db, user, profile.id)
    await db.commit()
    return profile


@router.delete("/travelers/{profile_id}", status_code=204)
async def delete_traveler(profile_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    profile = await _own_profile(db, user, profile_id)
    await db.delete(profile)
    await db.commit()
