from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

NonBlankString = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class LoginRequest(BaseModel):
    username: NonBlankString
    password: str = Field(min_length=1, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class BranchCreate(BaseModel):
    code: NonBlankString = Field(max_length=32)
    name: NonBlankString = Field(max_length=200)
    timezone: str = Field(default="UTC", max_length=64)

    @field_validator("code")
    @classmethod
    def normalize_code(cls, value: str) -> str:
        return value.upper()


class BranchResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    name: str
    timezone: str
    is_active: bool


class DepartmentCreate(BaseModel):
    code: NonBlankString = Field(max_length=32)
    name: NonBlankString = Field(max_length=200)

    @field_validator("code")
    @classmethod
    def normalize_code(cls, value: str) -> str:
        return value.upper()


class DepartmentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    branch_id: UUID
    code: str
    name: str
    is_active: bool


class BreakGlassRequest(BaseModel):
    target_entity_type: NonBlankString = Field(max_length=100)
    target_entity_id: NonBlankString = Field(max_length=100)
    reason: NonBlankString = Field(max_length=2000)
    department_id: UUID | None = None


class BreakGlassResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    actor_user_id: UUID
    branch_id: UUID
    department_id: UUID | None
    target_entity_type: str
    target_entity_id: str
    created_at: datetime
    expires_at: datetime


class CurrentUserResponse(BaseModel):
    user_id: UUID
    username: str
    display_name: str
    branch_id: UUID
    roles: list[str]
    permissions: list[str]


class AuditLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    actor_user_id: UUID
    actor_role: str
    branch_id: UUID
    severity: str
    action: str
    entity_type: str
    entity_id: str
    before_json: dict | None
    after_json: dict | None
    request_id: str
    created_at: datetime
