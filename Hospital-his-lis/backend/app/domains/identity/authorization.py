from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from fastapi import Depends, Header
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import actor_branch_id_context, actor_id_context
from app.core.database import get_db
from app.core.exceptions import AuthenticationError, PermissionDeniedError
from app.core.security import decode_access_token
from app.domains.identity.models import (
    Permission,
    Role,
    User,
    UserBranchRole,
    role_permissions,
)

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class Actor:
    user_id: UUID
    username: str
    display_name: str
    branch_id: UUID
    roles: tuple[str, ...]
    permissions: tuple[str, ...]
    scoped_permissions: tuple[tuple[str, UUID | None], ...]


async def get_current_actor(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    branch_header: str | None = Header(default=None, alias="X-Branch-Id"),
    db: AsyncSession = Depends(get_db),
) -> Actor:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthenticationError("Bearer token is required")
    if not branch_header:
        raise PermissionDeniedError("branch:scope")

    try:
        branch_id = UUID(branch_header)
    except ValueError as exc:
        raise PermissionDeniedError("branch:scope") from exc

    user_id = decode_access_token(credentials.credentials)
    user = await db.scalar(select(User).where(User.id == user_id, User.is_active.is_(True)))
    if user is None:
        raise AuthenticationError("User is inactive or no longer exists")

    now = datetime.now(UTC)
    role_rows = (
        await db.execute(
            select(
                Role.name,
                Permission.resource,
                Permission.action,
                UserBranchRole.department_id,
            )
            .select_from(UserBranchRole)
            .join(Role, Role.id == UserBranchRole.role_id)
            .outerjoin(role_permissions, role_permissions.c.role_id == Role.id)
            .outerjoin(Permission, Permission.id == role_permissions.c.permission_id)
            .where(
                UserBranchRole.user_id == user_id,
                UserBranchRole.branch_id == branch_id,
                UserBranchRole.valid_from <= now,
                or_(
                    UserBranchRole.valid_until.is_(None),
                    UserBranchRole.valid_until > now,
                ),
            )
        )
    ).all()
    if not role_rows:
        raise PermissionDeniedError("branch:access")

    roles = tuple(sorted({row.name for row in role_rows}))
    permissions = tuple(
        sorted(
            {
                f"{row.resource}:{row.action}"
                for row in role_rows
                if row.resource is not None and row.action is not None
            }
        )
    )
    actor_id_context.set(user.id)
    actor_branch_id_context.set(branch_id)
    return Actor(
        user_id=user.id,
        username=user.username,
        display_name=user.display_name,
        branch_id=branch_id,
        roles=roles,
        permissions=permissions,
        scoped_permissions=tuple(
            sorted(
                {
                    (
                        f"{row.resource}:{row.action}",
                        row.department_id,
                    )
                    for row in role_rows
                    if row.resource is not None and row.action is not None
                },
                key=lambda item: (item[0], str(item[1] or "")),
            )
        ),
    )


def permission_granted(
    actor: Actor,
    resource: str,
    action: str,
    department_id: UUID | None = None,
) -> bool:
    required = f"{resource}:{action}"
    candidates = {
        permission
        for permission, scope_department_id in actor.scoped_permissions
        if department_id is None
        or scope_department_id is None
        or scope_department_id == department_id
    }
    return required in candidates or "*:*" in candidates


def require_permission(resource: str, action: str, department_id: UUID | None = None):
    async def dependency(actor: Actor = Depends(get_current_actor)) -> Actor:
        if not permission_granted(actor, resource, action, department_id):
            raise PermissionDeniedError(f"{resource}:{action}")
        return actor

    return dependency


def assert_permission(
    actor: Actor,
    resource: str,
    action: str,
    department_id: UUID | None = None,
) -> None:
    if not permission_granted(actor, resource, action, department_id):
        raise PermissionDeniedError(f"{resource}:{action}")
