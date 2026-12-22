from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

import bcrypt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from pydantic import BaseModel, ValidationError

from app.config import get_settings

RoleType = Literal["admin", "editor", "viewer"]

_bearer_scheme = HTTPBearer(auto_error=False)


class TenantContext(BaseModel):
    user_id: UUID
    tenant_id: UUID
    role: RoleType
    acl_groups: list[str]


def hash_password(password: str) -> str:
    hashed = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt())
    return hashed.decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(
    ctx: TenantContext,
    expires_minutes: int | None = None,
) -> str:
    settings = get_settings()
    ttl_minutes = (
        expires_minutes if expires_minutes is not None else settings.jwt_expire_minutes
    )
    now = datetime.now(UTC)
    expire = now + timedelta(minutes=ttl_minutes)
    payload = {
        "sub": str(ctx.user_id),
        "tenant_id": str(ctx.tenant_id),
        "role": ctx.role,
        "acl_groups": ctx.acl_groups,
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    token: str = jwt.encode(
        payload,
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    return token


def decode_access_token(token: str) -> TenantContext:
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
        )
        return TenantContext(
            user_id=payload["sub"],
            tenant_id=payload["tenant_id"],
            role=payload["role"],
            acl_groups=payload["acl_groups"],
        )
    except (JWTError, KeyError, TypeError, ValueError, ValidationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


def get_current_tenant_context(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
) -> TenantContext:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return decode_access_token(credentials.credentials)


def require_roles(*allowed_roles: str) -> Callable[[TenantContext], TenantContext]:
    allowed = set(allowed_roles)

    def _role_guard(
        ctx: Annotated[TenantContext, Depends(get_current_tenant_context)],
    ) -> TenantContext:
        if ctx.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient role permissions",
            )
        return ctx

    return _role_guard
