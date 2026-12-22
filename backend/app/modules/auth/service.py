from __future__ import annotations

from dataclasses import dataclass

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.auth.models import Tenant, User
from app.modules.auth.schemas import (
    DemoPersonaInfo,
    DemoSwitchRequest,
    DemoTenantInfo,
    LoginRequest,
    MeResponse,
    RegisterRequest,
    TenantInfo,
    TokenResponse,
    UserInfo,
)
from app.shared.security import (
    RoleType,
    TenantContext,
    create_access_token,
    hash_password,
    verify_password,
)


@dataclass(frozen=True)
class _DemoPersonaSpec:
    role: RoleType
    email: str
    acl_groups: tuple[str, ...]


@dataclass(frozen=True)
class _DemoTenantSpec:
    name: str
    slug: str
    personas: tuple[_DemoPersonaSpec, ...]


_DEMO_PASSWORD = "demo-password-123"

_DEMO_TENANTS: tuple[_DemoTenantSpec, ...] = (
    _DemoTenantSpec(
        name="Acme FinTech",
        slug="acme-fintech",
        personas=(
            _DemoPersonaSpec(
                role="admin",
                email="admin@acme.demo",
                acl_groups=("general", "finance", "executive", "admin"),
            ),
            _DemoPersonaSpec(
                role="editor",
                email="editor@acme.demo",
                acl_groups=("general", "finance"),
            ),
            _DemoPersonaSpec(
                role="viewer",
                email="viewer@acme.demo",
                acl_groups=("general",),
            ),
        ),
    ),
    _DemoTenantSpec(
        name="Nova HealthTech",
        slug="nova-healthtech",
        personas=(
            _DemoPersonaSpec(
                role="admin",
                email="admin@nova.demo",
                acl_groups=("general", "clinical", "compliance", "admin"),
            ),
            _DemoPersonaSpec(
                role="editor",
                email="editor@nova.demo",
                acl_groups=("general", "clinical"),
            ),
            _DemoPersonaSpec(
                role="viewer",
                email="viewer@nova.demo",
                acl_groups=("general",),
            ),
        ),
    ),
)

_DEMO_SLUGS = frozenset(spec.slug for spec in _DEMO_TENANTS)


def _as_role(value: str) -> RoleType:
    if value == "admin":
        return "admin"
    if value == "editor":
        return "editor"
    if value == "viewer":
        return "viewer"
    raise HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="Invalid user role stored in database",
    )


def _build_token_response(user: User, tenant: Tenant) -> TokenResponse:
    role = _as_role(user.role)
    ctx = TenantContext(
        user_id=user.id,
        tenant_id=tenant.id,
        role=role,
        acl_groups=list(user.acl_groups),
    )
    token = create_access_token(ctx)
    return TokenResponse(
        access_token=token,
        user=UserInfo.model_validate(user),
        tenant=TenantInfo.model_validate(tenant),
    )


async def register_tenant(db: AsyncSession, req: RegisterRequest) -> TokenResponse:
    existing_slug = await db.scalar(select(Tenant.id).where(Tenant.slug == req.tenant_slug))
    if existing_slug is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Tenant slug already exists",
        )

    existing_email = await db.scalar(select(User.id).where(User.email == req.email))
    if existing_email is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email already registered",
        )

    tenant = Tenant(name=req.tenant_name, slug=req.tenant_slug)
    db.add(tenant)
    await db.flush()

    user = User(
        tenant_id=tenant.id,
        email=req.email,
        password_hash=hash_password(req.password),
        role="admin",
        acl_groups=["general", "admin"],
    )
    db.add(user)

    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Tenant slug or email already exists",
        ) from exc

    await db.refresh(tenant)
    await db.refresh(user)
    return _build_token_response(user, tenant)


async def authenticate_user(db: AsyncSession, req: LoginRequest) -> TokenResponse:
    stmt = (
        select(User)
        .options(selectinload(User.tenant))
        .where(User.email == req.email)
    )
    user = await db.scalar(stmt)
    if user is None or not verify_password(req.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    return _build_token_response(user, user.tenant)


async def get_me(db: AsyncSession, ctx: TenantContext) -> MeResponse:
    stmt = (
        select(User)
        .options(selectinload(User.tenant))
        .where(User.id == ctx.user_id, User.tenant_id == ctx.tenant_id)
    )
    user = await db.scalar(stmt)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User no longer exists",
        )
    return MeResponse(
        user=UserInfo.model_validate(user),
        tenant=TenantInfo.model_validate(user.tenant),
    )


async def seed_demo_tenants(db: AsyncSession) -> list[DemoTenantInfo]:
    changed = False
    demo_password_hash: str | None = None

    for spec in _DEMO_TENANTS:
        tenant = await db.scalar(select(Tenant).where(Tenant.slug == spec.slug))
        if tenant is None:
            tenant = Tenant(name=spec.name, slug=spec.slug)
            db.add(tenant)
            await db.flush()
            changed = True

        for persona in spec.personas:
            existing_user = await db.scalar(
                select(User.id).where(User.email == persona.email)
            )
            if existing_user is None:
                if demo_password_hash is None:
                    demo_password_hash = hash_password(_DEMO_PASSWORD)
                db.add(
                    User(
                        tenant_id=tenant.id,
                        email=persona.email,
                        password_hash=demo_password_hash,
                        role=persona.role,
                        acl_groups=list(persona.acl_groups),
                    )
                )
                changed = True

    if changed:
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()

    return [
        DemoTenantInfo(
            name=spec.name,
            slug=spec.slug,
            personas=[
                DemoPersonaInfo(
                    role=p.role,
                    email=p.email,
                    acl_groups=list(p.acl_groups),
                )
                for p in spec.personas
            ],
        )
        for spec in _DEMO_TENANTS
    ]


async def list_demo_tenants(db: AsyncSession) -> list[DemoTenantInfo]:
    return await seed_demo_tenants(db)


async def switch_demo_tenant(db: AsyncSession, req: DemoSwitchRequest) -> TokenResponse:
    if req.tenant_slug not in _DEMO_SLUGS:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Demo tenant not found",
        )

    await seed_demo_tenants(db)

    tenant = await db.scalar(select(Tenant).where(Tenant.slug == req.tenant_slug))
    if tenant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Demo tenant not found",
        )

    user = await db.scalar(
        select(User).where(User.tenant_id == tenant.id, User.role == req.role)
    )
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Demo persona not found",
        )

    return _build_token_response(user, tenant)
