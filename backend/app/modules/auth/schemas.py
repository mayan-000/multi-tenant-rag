from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.shared.security import RoleType


def _normalize_email(value: str) -> str:
    cleaned = value.strip().lower()
    if "@" not in cleaned or cleaned.startswith("@") or cleaned.endswith("@"):
        raise ValueError("Invalid email address")
    return cleaned


class RegisterRequest(BaseModel):
    tenant_name: str = Field(min_length=2, max_length=100)
    tenant_slug: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9-]+$")
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("tenant_name")
    @classmethod
    def _strip_tenant_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Tenant name must be at least 2 characters")
        return cleaned

    @field_validator("email")
    @classmethod
    def _validate_email(cls, value: str) -> str:
        return _normalize_email(value)


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def _validate_email(cls, value: str) -> str:
        return _normalize_email(value)


class TenantInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    slug: str
    max_docs: int
    created_at: datetime


class UserInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    email: str
    role: RoleType
    acl_groups: list[str]
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserInfo
    tenant: TenantInfo


class MeResponse(BaseModel):
    user: UserInfo
    tenant: TenantInfo


class DemoPersonaInfo(BaseModel):
    role: RoleType
    email: str
    acl_groups: list[str]


class DemoTenantInfo(BaseModel):
    name: str
    slug: str
    personas: list[DemoPersonaInfo]


class DemoSwitchRequest(BaseModel):
    tenant_slug: str = Field(min_length=2, max_length=64)
    role: RoleType = "admin"
