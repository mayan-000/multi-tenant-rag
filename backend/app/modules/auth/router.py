from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth.schemas import (
    DemoSwitchRequest,
    DemoTenantInfo,
    LoginRequest,
    MeResponse,
    RegisterRequest,
    TokenResponse,
)
from app.modules.auth.service import (
    authenticate_user,
    get_me,
    list_demo_tenants,
    register_tenant,
    switch_demo_tenant,
)
from app.shared.database import get_db
from app.shared.security import TenantContext, get_current_tenant_context

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(
    req: RegisterRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TokenResponse:
    return await register_tenant(db, req)


@router.post("/login", response_model=TokenResponse)
async def login(
    req: LoginRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TokenResponse:
    return await authenticate_user(db, req)


@router.get("/me", response_model=MeResponse)
async def me(
    ctx: Annotated[TenantContext, Depends(get_current_tenant_context)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> MeResponse:
    return await get_me(db, ctx)


@router.get("/demo-tenants", response_model=list[DemoTenantInfo])
async def demo_tenants(
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[DemoTenantInfo]:
    return await list_demo_tenants(db)


@router.post("/demo-switch", response_model=TokenResponse)
async def demo_switch(
    req: DemoSwitchRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TokenResponse:
    return await switch_demo_tenant(db, req)
