import logging
from contextlib import asynccontextmanager

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import func, select

from .config import get_settings
from .database import SessionLocal, create_all
from .models import User
from .routers import admin, auth, bookings, checkout, flights, hotels, public, trips
from .services import bookings as booking_svc
from .services import checkout as checkout_svc
from .services import status_sim
from .services.locks import init_lock_manager

logger = logging.getLogger("skystay")
settings = get_settings()


async def job_expire_holds() -> None:
    async with SessionLocal() as db:
        released = await checkout_svc.expire_stale(db)
        if released:
            logger.info("Released %d expired checkout hold(s)", released)


async def job_simulate_status() -> None:
    async with SessionLocal() as db:
        changes = await status_sim.simulate_tick(db, max_changes=2)
        if changes:
            logger.info("Flight status simulator: %s", changes)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_lock_manager(settings.redis_url)
    if settings.auto_create_tables:
        await create_all()
    if settings.seed_on_startup:
        async with SessionLocal() as db:
            empty = (await db.scalar(select(func.count(User.id)))) == 0
        if empty:
            import seed

            await seed.seed_database()
    scheduler = None
    if settings.scheduler_enabled:
        scheduler = AsyncIOScheduler(timezone="UTC")
        scheduler.add_job(job_expire_holds, "interval", seconds=30, id="expire_holds", max_instances=1, coalesce=True)
        scheduler.add_job(
            job_simulate_status,
            "interval",
            seconds=settings.status_sim_interval_seconds,
            id="status_sim",
            max_instances=1,
            coalesce=True,
        )
        scheduler.start()
    yield
    if scheduler:
        scheduler.shutdown(wait=False)


app = FastAPI(title=settings.app_name, version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(checkout_svc.CheckoutError)
async def checkout_error_handler(_: Request, exc: checkout_svc.CheckoutError):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})


@app.exception_handler(booking_svc.BookingError)
async def booking_error_handler(_: Request, exc: booking_svc.BookingError):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})


for r in (auth, flights, hotels, checkout, bookings, trips, public, admin):
    app.include_router(r.router)
