import logging

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.core.context import request_id_context
from app.core.exceptions import WardGridError
from app.core.middleware import RequestContextMiddleware
from app.domains.identity.router import router as identity_router

logger = logging.getLogger(__name__)


def error_response(
    request: Request, code: str, message: str, status_code: int, details=None
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "code": code,
            "message": message,
            "details": details,
            "request_id": request_id_context.get() or getattr(request.state, "request_id", ""),
        },
    )


settings = get_settings()
app = FastAPI(
    title="wardgrid-his API",
    version="0.1.0",
    openapi_url="/api/v1/openapi.json",
    docs_url="/docs",
)
app.add_middleware(RequestContextMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(WardGridError)
async def wardgrid_error_handler(request: Request, exc: WardGridError):
    return error_response(
        request,
        exc.code,
        exc.message,
        exc.status_code,
        jsonable_encoder(exc.details),
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    return error_response(
        request,
        "VALIDATION_ERROR",
        "Request validation failed",
        422,
        jsonable_encoder(exc.errors()),
    )


@app.exception_handler(HTTPException)
async def http_error_handler(request: Request, exc: HTTPException):
    return error_response(
        request,
        "HTTP_ERROR",
        str(exc.detail),
        exc.status_code,
        None,
    )


@app.exception_handler(IntegrityError)
async def integrity_error_handler(request: Request, exc: IntegrityError):
    logger.warning("Database constraint violation", exc_info=exc)
    return error_response(
        request,
        "CONSTRAINT_VIOLATION",
        "The requested change violates a data integrity rule",
        status.HTTP_409_CONFLICT,
        None,
    )


@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, exc: Exception):
    logger.exception("Unhandled request failure", exc_info=exc)
    return error_response(
        request,
        "INTERNAL_ERROR",
        "An unexpected error occurred",
        status.HTTP_500_INTERNAL_SERVER_ERROR,
        None,
    )


@app.get("/healthz", tags=["system"])
async def health():
    return {"status": "ok", "service": "wardgrid-his"}


app.include_router(identity_router)
