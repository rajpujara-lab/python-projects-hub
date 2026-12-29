from collections.abc import Awaitable, Callable
from uuid import uuid4

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.context import (
    actor_branch_id_context,
    actor_id_context,
    request_id_context,
)


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request_id = request.headers.get("X-Request-Id") or str(uuid4())
        request_id_token = request_id_context.set(request_id)
        actor_id_token = actor_id_context.set(None)
        branch_id_token = actor_branch_id_context.set(None)
        request.state.request_id = request_id
        try:
            response = await call_next(request)
            response.headers["X-Request-Id"] = request_id
            return response
        finally:
            actor_branch_id_context.reset(branch_id_token)
            actor_id_context.reset(actor_id_token)
            request_id_context.reset(request_id_token)
