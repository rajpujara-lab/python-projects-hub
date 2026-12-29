from contextvars import ContextVar
from uuid import UUID

request_id_context: ContextVar[str] = ContextVar("request_id", default="")
actor_id_context: ContextVar[UUID | None] = ContextVar("actor_id", default=None)
actor_branch_id_context: ContextVar[UUID | None] = ContextVar("actor_branch_id", default=None)
