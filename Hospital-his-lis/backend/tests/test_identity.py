from datetime import datetime
from uuid import UUID

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.domains.identity.authorization import Actor, permission_granted
from app.domains.identity.models import AuditLog, BreakGlassEvent, Department
from tests.conftest import branch_id, login


async def test_health_has_request_id(client):
    response = await client.get("/healthz", headers={"X-Request-Id": "test-request-1"})

    assert response.status_code == 200
    assert response.headers["X-Request-Id"] == "test-request-1"
    assert response.json()["service"] == "wardgrid-his"


async def test_authentication_and_branch_scope(client, db_session_factory):
    central_id = await branch_id(db_session_factory, "CENTRAL")
    riverside_id = await branch_id(db_session_factory, "RIVERSIDE")
    token = await login(client, "doctor.central")

    response = await client.get(
        "/api/v1/identity/me",
        headers={
            "Authorization": f"Bearer {token}",
            "X-Branch-Id": central_id,
        },
    )
    assert response.status_code == 200
    assert response.json()["branch_id"] == central_id

    wrong_branch = await client.get(
        "/api/v1/branches",
        headers={
            "Authorization": f"Bearer {token}",
            "X-Branch-Id": riverside_id,
        },
    )
    assert wrong_branch.status_code == 403
    assert wrong_branch.json()["code"] == "PERMISSION_DENIED"
    assert wrong_branch.json()["request_id"]


async def test_permission_denial_and_consistent_error(client, db_session_factory):
    central_id = await branch_id(db_session_factory, "CENTRAL")
    token = await login(client, "doctor.central")

    response = await client.post(
        "/api/v1/departments",
        json={"code": "ICU", "name": "Intensive Care"},
        headers={
            "Authorization": f"Bearer {token}",
            "X-Branch-Id": central_id,
            "X-Request-Id": "permission-check",
        },
    )

    assert response.status_code == 403
    assert response.json() == {
        "code": "PERMISSION_DENIED",
        "message": "Permission 'department:create' is not granted for this branch",
        "details": {"permission": "department:create"},
        "request_id": "permission-check",
    }


async def test_branch_change_and_audit_share_transaction(client, db_session_factory):
    central_id = await branch_id(db_session_factory, "CENTRAL")
    token = await login(client, "administrator.central")

    response = await client.post(
        "/api/v1/departments",
        json={"code": "RAD", "name": "Radiology"},
        headers={
            "Authorization": f"Bearer {token}",
            "X-Branch-Id": central_id,
            "X-Request-Id": "audit-request-123",
        },
    )

    assert response.status_code == 201
    department_id = response.json()["id"]
    async with db_session_factory() as db:
        department = await db.scalar(select(Department).where(Department.id == UUID(department_id)))
        audit = await db.scalar(select(AuditLog).where(AuditLog.request_id == "audit-request-123"))
    assert department is not None
    assert audit is not None
    assert audit.action == "department:create"
    assert audit.entity_id == department_id
    assert audit.after_json["branch_id"] == central_id


async def test_break_glass_requires_reason_and_audits_grant(client, db_session_factory):
    central_id = await branch_id(db_session_factory, "CENTRAL")
    token = await login(client, "doctor.central")
    headers = {
        "Authorization": f"Bearer {token}",
        "X-Branch-Id": central_id,
    }

    invalid = await client.post(
        "/api/v1/break-glass",
        json={
            "target_entity_type": "patient",
            "target_entity_id": "synthetic-patient-001",
            "reason": "   ",
        },
        headers=headers,
    )
    assert invalid.status_code == 422
    assert invalid.json()["code"] == "VALIDATION_ERROR"

    response = await client.post(
        "/api/v1/break-glass",
        json={
            "target_entity_type": "patient",
            "target_entity_id": "synthetic-patient-001",
            "reason": "Emergency clinical review for restricted synthetic record",
        },
        headers=headers,
    )
    assert response.status_code == 201
    granted = response.json()
    created_at = datetime.fromisoformat(granted["created_at"])
    expires_at = datetime.fromisoformat(granted["expires_at"])
    assert created_at.tzinfo is not None
    assert int((expires_at - created_at).total_seconds()) == 30 * 60

    async with db_session_factory() as db:
        event = await db.scalar(
            select(BreakGlassEvent).where(BreakGlassEvent.id == UUID(granted["id"]))
        )
        audit = await db.scalar(select(AuditLog).where(AuditLog.action == "break_glass:grant"))
    assert event is not None
    assert audit is not None
    assert audit.severity == "HIGH"
    assert audit.after_json["event_id"] == str(event.id)


def test_department_scoped_permission_is_not_flattened():
    department_id = UUID("11111111-1111-4111-8111-111111111111")
    other_department_id = UUID("22222222-2222-4222-8222-222222222222")
    actor = Actor(
        user_id=UUID("33333333-3333-4333-8333-333333333333"),
        username="synthetic.department.clinician",
        display_name="Synthetic Department Clinician",
        branch_id=UUID("44444444-4444-4444-8444-444444444444"),
        roles=("doctor",),
        permissions=("patient:read",),
        scoped_permissions=(("patient:read", department_id),),
    )

    assert permission_granted(actor, "patient", "read", department_id)
    assert not permission_granted(actor, "patient", "read", other_department_id)


async def test_audit_logs_reject_update_and_delete(client, db_session_factory):
    central_id = await branch_id(db_session_factory, "CENTRAL")
    token = await login(client, "administrator.central")
    response = await client.post(
        "/api/v1/departments",
        json={"code": "OT", "name": "Operating Theatre"},
        headers={
            "Authorization": f"Bearer {token}",
            "X-Branch-Id": central_id,
        },
    )
    assert response.status_code == 201

    async with db_session_factory() as db:
        audit_id = await db.scalar(select(AuditLog.id))
        assert audit_id is not None
        with pytest.raises(IntegrityError):
            await db.execute(
                update(AuditLog).where(AuditLog.id == audit_id).values(action="tampered")
            )
        await db.rollback()

        await db.execute(select(AuditLog).where(AuditLog.id == audit_id))
        with pytest.raises(IntegrityError):
            await db.delete(await db.scalar(select(AuditLog).where(AuditLog.id == audit_id)))
            await db.flush()
