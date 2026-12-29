import argparse
import asyncio
import os
from uuid import UUID, uuid5

from app.core.database import SessionFactory
from app.core.security import hash_password
from app.domains.identity.models import (
    Branch,
    Department,
    Permission,
    Role,
    User,
    UserBranchRole,
)

NAMESPACE = UUID("f4f6a5b2-7b6a-4f78-9b2b-3c75bd1e1a0d")

ROLE_DEFINITIONS = {
    "administrator": (
        "Full branch administration",
        {"*:*"},
    ),
    "doctor": (
        "Clinical physician",
        {
            "identity:read",
            "branch:read",
            "department:read",
            "patient:read",
            "patient:break_glass",
            "order:create",
            "result:read",
        },
    ),
    "nurse": (
        "Nursing station clinician",
        {
            "identity:read",
            "branch:read",
            "department:read",
            "patient:read",
            "patient:break_glass",
            "vital:create",
            "medication_admin:create",
        },
    ),
    "reception": (
        "Registration and ADT receptionist",
        {
            "identity:read",
            "branch:read",
            "department:read",
            "patient:read",
            "patient:create",
            "admission:create",
        },
    ),
    "lab_technician": (
        "Laboratory bench technician",
        {
            "identity:read",
            "branch:read",
            "department:read",
            "specimen:update",
            "lab_result:create",
            "lab_result:verify",
        },
    ),
    "pharmacist": (
        "Pharmacy stock and dispensing user",
        {
            "identity:read",
            "branch:read",
            "department:read",
            "stock:move",
            "dispense:create",
        },
    ),
    "cashier": (
        "Billing cashier",
        {
            "identity:read",
            "branch:read",
            "department:read",
            "billing:read",
            "deposit:post",
            "invoice:create",
        },
    ),
    "auditor": (
        "Read-only audit and reporting user",
        {
            "identity:read",
            "branch:read",
            "department:read",
            "audit:read",
        },
    ),
}


def stable_id(kind: str, value: str) -> UUID:
    return uuid5(NAMESPACE, f"{kind}:{value}")


async def seed(password: str) -> None:
    password_hash = hash_password(password)
    async with SessionFactory() as db:
        branches: list[Branch] = []
        for code, name, timezone in (
            ("CENTRAL", "Wardgrid Central Hospital", "Asia/Kathmandu"),
            ("RIVERSIDE", "Wardgrid Riverside Hospital", "Asia/Kathmandu"),
        ):
            branch = Branch(
                id=stable_id("branch", code),
                code=code,
                name=name,
                timezone=timezone,
                is_active=True,
            )
            branches.append(await db.merge(branch))

        await db.flush()

        for branch in branches:
            for code, name in (
                ("ADMIN", "Hospital Administration"),
                ("EMERGENCY", "Emergency Department"),
                ("INPATIENT", "Inpatient Services"),
                ("LAB", "Diagnostic Laboratory"),
                ("PHARMACY", "Pharmacy"),
                ("BILLING", "Billing"),
            ):
                await db.merge(
                    Department(
                        id=stable_id("department", f"{branch.code}:{code}"),
                        branch_id=branch.id,
                        code=code,
                        name=name,
                        is_active=True,
                    )
                )

        permission_names = sorted(
            {
                permission
                for _, permissions in ROLE_DEFINITIONS.values()
                for permission in permissions
            }
        )
        permissions: dict[str, Permission] = {}
        for permission_name in permission_names:
            resource, action = permission_name.split(":", 1)
            permission = Permission(
                id=stable_id("permission", permission_name),
                resource=resource,
                action=action,
            )
            permission = await db.merge(permission)
            permissions[permission_name] = permission

        await db.flush()
        roles: dict[str, Role] = {}
        for role_name, (description, assigned_permissions) in ROLE_DEFINITIONS.items():
            role = Role(
                id=stable_id("role", role_name),
                name=role_name,
                description=description,
                is_system=True,
            )
            role = await db.merge(role)
            role_permissions = [permissions[name] for name in sorted(assigned_permissions)]
            for permission in role_permissions:
                if permission not in role.permissions:
                    role.permissions.append(permission)
            roles[role_name] = role

        await db.flush()

        for branch in branches:
            for role_name in ROLE_DEFINITIONS:
                username = f"{role_name}.{branch.code.lower()}"
                user = User(
                    id=stable_id("user", username),
                    username=username,
                    display_name=f"Synthetic {role_name.replace('_', ' ').title()}",
                    email=f"{username}@example.invalid",
                    password_hash=password_hash,
                    is_active=True,
                )
                user = await db.merge(user)
                await db.merge(
                    UserBranchRole(
                        id=stable_id("user_branch_role", f"{user.id}:{branch.id}:{role_name}"),
                        user_id=user.id,
                        branch_id=branch.id,
                        role_id=roles[role_name].id,
                    )
                )

        await db.commit()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--password",
        help="Local seed password; defaults to SEED_DEFAULT_PASSWORD",
    )
    args = parser.parse_args()
    password = args.password or os.getenv("SEED_DEFAULT_PASSWORD")
    if not password or len(password) < 12:
        raise SystemExit(
            "Set SEED_DEFAULT_PASSWORD or --password to a synthetic password of 12+ characters"
        )
    asyncio.run(seed(password))
    print("Seed complete. Synthetic identity data is ready.")


if __name__ == "__main__":
    main()
