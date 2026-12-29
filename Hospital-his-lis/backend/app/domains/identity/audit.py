from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import request_id_context
from app.domains.identity.authorization import Actor
from app.domains.identity.models import AuditLog


async def append_audit_log(
    db: AsyncSession,
    actor: Actor,
    *,
    action: str,
    entity_type: str,
    entity_id: str,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
    severity: str = "NORMAL",
) -> AuditLog:
    entry = AuditLog(
        actor_user_id=actor.user_id,
        actor_role=",".join(actor.roles),
        branch_id=actor.branch_id,
        severity=severity,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        before_json=before,
        after_json=after,
        request_id=request_id_context.get(),
    )
    db.add(entry)
    await db.flush()
    return entry
