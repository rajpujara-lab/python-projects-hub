import os
from collections.abc import AsyncIterator
from uuid import UUID, uuid5

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("JWT_SECRET", "test-only-secret-that-is-at-least-thirty-two-characters")

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.core.security import hash_password
from app.domains.identity.models import (
    Branch,
    Department,
    Permission,
    Role,
    User,
    UserBranchRole,
)
from app.main import app

NAMESPACE = UUID("f4f6a5b2-7b6a-4f78-9b2b-3c75bd1e1a0d")
TEST_PASSWORD = "Synthetic-password-123"


@pytest.fixture
async def db_session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(
        "sqlite+aiosqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        await connection.execute(
            text(
                """
                CREATE TRIGGER prevent_audit_update
                BEFORE UPDATE ON audit_logs
                BEGIN
                    SELECT RAISE(ABORT, 'audit_logs is append-only');
                END;
                """
            )
        )
        await connection.execute(
            text(
                """
                CREATE TRIGGER prevent_audit_delete
                BEFORE DELETE ON audit_logs
                BEGIN
                    SELECT RAISE(ABORT, 'audit_logs is append-only');
                END;
                """
            )
        )

    async with factory() as db:
        central = Branch(
            id=uuid5(NAMESPACE, "branch:CENTRAL"),
            code="CENTRAL",
            name="Synthetic Central",
            timezone="Asia/Kathmandu",
            is_active=True,
        )
        riverside = Branch(
            id=uuid5(NAMESPACE, "branch:RIVERSIDE"),
            code="RIVERSIDE",
            name="Synthetic Riverside",
            timezone="Asia/Kathmandu",
            is_active=True,
        )
        db.add_all([central, riverside])
        await db.flush()

        db.add_all(
            [
                Department(
                    id=uuid5(NAMESPACE, "department:CENTRAL:EMERGENCY"),
                    branch_id=central.id,
                    code="EMERGENCY",
                    name="Emergency",
                    is_active=True,
                ),
                Department(
                    id=uuid5(NAMESPACE, "department:RIVERSIDE:EMERGENCY"),
                    branch_id=riverside.id,
                    code="EMERGENCY",
                    name="Emergency",
                    is_active=True,
                ),
            ]
        )

        wildcard = Permission(id=uuid5(NAMESPACE, "permission:*:*"), resource="*", action="*")
        clinician_permissions = [
            Permission(
                id=uuid5(NAMESPACE, f"permission:{resource}:{action}"),
                resource=resource,
                action=action,
            )
            for resource, action in (
                ("identity", "read"),
                ("branch", "read"),
                ("department", "read"),
                ("patient", "break_glass"),
            )
        ]
        audit_read = Permission(
            id=uuid5(NAMESPACE, "permission:audit:read"),
            resource="audit",
            action="read",
        )
        admin = Role(
            id=uuid5(NAMESPACE, "role:administrator"),
            name="administrator",
            description="Test administrator",
            is_system=True,
            permissions=[wildcard],
        )
        doctor = Role(
            id=uuid5(NAMESPACE, "role:doctor"),
            name="doctor",
            description="Test doctor",
            is_system=True,
            permissions=clinician_permissions,
        )
        auditor = Role(
            id=uuid5(NAMESPACE, "role:auditor"),
            name="auditor",
            description="Test auditor",
            is_system=True,
            permissions=[audit_read],
        )
        db.add_all([admin, doctor, auditor])
        await db.flush()

        password_hash = hash_password(TEST_PASSWORD)
        users = [
            User(
                id=uuid5(NAMESPACE, "user:administrator.central"),
                username="administrator.central",
                display_name="Synthetic Administrator",
                password_hash=password_hash,
                is_active=True,
            ),
            User(
                id=uuid5(NAMESPACE, "user:doctor.central"),
                username="doctor.central",
                display_name="Synthetic Doctor",
                password_hash=password_hash,
                is_active=True,
            ),
            User(
                id=uuid5(NAMESPACE, "user:doctor.riverside"),
                username="doctor.riverside",
                display_name="Synthetic Riverside Doctor",
                password_hash=password_hash,
                is_active=True,
            ),
        ]
        db.add_all(users)
        await db.flush()
        db.add_all(
            [
                UserBranchRole(
                    user_id=users[0].id,
                    branch_id=central.id,
                    role_id=admin.id,
                ),
                UserBranchRole(
                    user_id=users[1].id,
                    branch_id=central.id,
                    role_id=doctor.id,
                ),
                UserBranchRole(
                    user_id=users[2].id,
                    branch_id=riverside.id,
                    role_id=doctor.id,
                ),
            ]
        )
        await db.commit()

    yield factory
    await engine.dispose()


@pytest.fixture
async def client(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncClient]:
    async def override_db() -> AsyncIterator[AsyncSession]:
        async with db_session_factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_db] = override_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as test_client:
        yield test_client
    app.dependency_overrides.clear()


async def login(client: AsyncClient, username: str) -> str:
    response = await client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": TEST_PASSWORD},
    )
    assert response.status_code == 200
    return response.json()["access_token"]


async def branch_id(db_session_factory: async_sessionmaker[AsyncSession], code: str) -> str:
    async with db_session_factory() as db:
        value = await db.scalar(select(Branch.id).where(Branch.code == code))
    assert value is not None
    return str(value)
