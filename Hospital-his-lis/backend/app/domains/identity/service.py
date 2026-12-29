from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import AuthenticationError, WardGridError
from app.core.security import create_access_token, verify_password
from app.domains.identity.audit import append_audit_log
from app.domains.identity.authorization import Actor, assert_permission
from app.domains.identity.models import Branch, BreakGlassEvent, Department, User
from app.domains.identity.schemas import (
    BranchCreate,
    BreakGlassRequest,
    DepartmentCreate,
)


async def authenticate(db: AsyncSession, username: str, password: str) -> tuple[str, int]:
    user = await db.scalar(select(User).where(User.username == username, User.is_active.is_(True)))
    if user is None or not verify_password(password, user.password_hash):
        raise AuthenticationError()
    return create_access_token(user.id)


async def create_branch(db: AsyncSession, actor: Actor, payload: BranchCreate) -> Branch:
    branch = Branch(**payload.model_dump())
    db.add(branch)
    try:
        await db.flush()
    except IntegrityError as exc:
        raise WardGridError(
            "BRANCH_ALREADY_EXISTS",
            f"Branch code '{payload.code}' already exists",
            status_code=409,
        ) from exc
    await append_audit_log(
        db,
        actor,
        action="branch:create",
        entity_type="branch",
        entity_id=str(branch.id),
        before=None,
        after={
            "code": branch.code,
            "name": branch.name,
            "timezone": branch.timezone,
            "is_active": branch.is_active,
        },
    )
    return branch


async def create_department(
    db: AsyncSession, actor: Actor, branch_id: UUID, payload: DepartmentCreate
) -> Department:
    if branch_id != actor.branch_id:
        raise WardGridError(
            "BRANCH_SCOPE_MISMATCH",
            "Department branch does not match the active branch",
            status_code=403,
        )
    department = Department(branch_id=branch_id, **payload.model_dump())
    db.add(department)
    try:
        await db.flush()
    except IntegrityError as exc:
        raise WardGridError(
            "DEPARTMENT_ALREADY_EXISTS",
            f"Department code '{payload.code}' already exists in this branch",
            status_code=409,
        ) from exc
    await append_audit_log(
        db,
        actor,
        action="department:create",
        entity_type="department",
        entity_id=str(department.id),
        before=None,
        after={
            "branch_id": str(department.branch_id),
            "code": department.code,
            "name": department.name,
            "is_active": department.is_active,
        },
    )
    return department


async def grant_break_glass(
    db: AsyncSession, actor: Actor, payload: BreakGlassRequest
) -> BreakGlassEvent:
    assert_permission(
        actor,
        "patient",
        "break_glass",
        payload.department_id,
    )
    if payload.department_id is not None:
        department = await db.scalar(
            select(Department).where(
                Department.id == payload.department_id,
                Department.branch_id == actor.branch_id,
                Department.is_active.is_(True),
            )
        )
        if department is None:
            raise WardGridError(
                "DEPARTMENT_NOT_FOUND",
                "Department does not belong to the active branch",
                status_code=404,
            )

    now = datetime.now(UTC)
    event = BreakGlassEvent(
        actor_user_id=actor.user_id,
        branch_id=actor.branch_id,
        department_id=payload.department_id,
        target_entity_type=payload.target_entity_type,
        target_entity_id=payload.target_entity_id,
        reason=payload.reason,
        created_at=now,
        expires_at=now + timedelta(minutes=get_settings().break_glass_minutes),
    )
    db.add(event)
    await db.flush()
    await append_audit_log(
        db,
        actor,
        action="break_glass:grant",
        entity_type=payload.target_entity_type,
        entity_id=payload.target_entity_id,
        severity="HIGH",
        before=None,
        after={
            "event_id": str(event.id),
            "reason": event.reason,
            "expires_at": event.expires_at.isoformat(),
        },
    )
    return event
