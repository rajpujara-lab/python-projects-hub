from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.domains.identity.authorization import Actor, require_permission
from app.domains.identity.models import AuditLog, Branch, Department
from app.domains.identity.schemas import (
    AuditLogResponse,
    BranchCreate,
    BranchResponse,
    BreakGlassRequest,
    BreakGlassResponse,
    CurrentUserResponse,
    DepartmentCreate,
    DepartmentResponse,
    LoginRequest,
    TokenResponse,
)
from app.domains.identity.service import (
    authenticate,
    create_branch,
    create_department,
    grant_break_glass,
)

router = APIRouter(prefix="/api/v1", tags=["identity"])


@router.post("/auth/login", response_model=TokenResponse)
async def login(payload: LoginRequest, db: AsyncSession = Depends(get_db)):
    access_token, expires_in = await authenticate(db, payload.username, payload.password)
    return TokenResponse(access_token=access_token, expires_in=expires_in)


@router.get("/identity/me", response_model=CurrentUserResponse)
async def current_user(
    actor: Actor = Depends(require_permission("identity", "read")),
):
    return CurrentUserResponse(
        user_id=actor.user_id,
        username=actor.username,
        display_name=actor.display_name,
        branch_id=actor.branch_id,
        roles=list(actor.roles),
        permissions=list(actor.permissions),
    )


@router.get("/branches", response_model=list[BranchResponse])
async def list_branches(
    actor: Actor = Depends(require_permission("branch", "read")),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Branch).where(Branch.id == actor.branch_id))
    return list(result.scalars().all())


@router.post(
    "/branches",
    response_model=BranchResponse,
    status_code=status.HTTP_201_CREATED,
)
async def post_branch(
    payload: BranchCreate,
    actor: Actor = Depends(require_permission("branch", "create")),
    db: AsyncSession = Depends(get_db),
):
    return await create_branch(db, actor, payload)


@router.get("/departments", response_model=list[DepartmentResponse])
async def list_departments(
    actor: Actor = Depends(require_permission("department", "read")),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Department).where(Department.branch_id == actor.branch_id).order_by(Department.code)
    )
    return list(result.scalars().all())


@router.post(
    "/departments",
    response_model=DepartmentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def post_department(
    payload: DepartmentCreate,
    actor: Actor = Depends(require_permission("department", "create")),
    db: AsyncSession = Depends(get_db),
):
    return await create_department(db, actor, actor.branch_id, payload)


@router.post(
    "/break-glass",
    response_model=BreakGlassResponse,
    status_code=status.HTTP_201_CREATED,
)
async def post_break_glass(
    payload: BreakGlassRequest,
    actor: Actor = Depends(require_permission("patient", "break_glass")),
    db: AsyncSession = Depends(get_db),
):
    return await grant_break_glass(db, actor, payload)


@router.get("/audit-logs", response_model=list[AuditLogResponse])
async def list_audit_logs(
    actor: Actor = Depends(require_permission("audit", "read")),
    db: AsyncSession = Depends(get_db),
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
):
    result = await db.execute(
        select(AuditLog)
        .where(AuditLog.branch_id == actor.branch_id)
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
    )
    return list(result.scalars().all())
