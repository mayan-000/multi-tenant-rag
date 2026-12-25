from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

from fastapi import Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.config import get_settings
from app.shared.security import TenantContext, get_current_tenant_context


class Base(DeclarativeBase):
    """Shared SQLAlchemy 2.0 declarative base."""


_settings = get_settings()

app_engine: AsyncEngine = create_async_engine(
    _settings.database_url,
    pool_pre_ping=True,
)

worker_engine: AsyncEngine = create_async_engine(
    _settings.worker_database_url,
    pool_pre_ping=True,
)

AppSessionLocal: async_sessionmaker[AsyncSession] = async_sessionmaker(
    bind=app_engine,
    class_=AsyncSession,
    expire_on_commit=False,
)

WorkerSessionLocal: async_sessionmaker[AsyncSession] = async_sessionmaker(
    bind=worker_engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def set_tenant_context(session: AsyncSession, tenant_id: UUID) -> None:
    """Bind transaction-local tenant context for PostgreSQL FORCE RLS."""
    await session.execute(
        text("SELECT set_config('app.current_tenant_id', :tid, true)"),
        {"tid": str(tenant_id)},
    )


@asynccontextmanager
async def tenant_session(tenant_id: UUID) -> AsyncIterator[AsyncSession]:
    """Open a transaction-scoped AsyncSession with app.current_tenant_id set."""
    async with AppSessionLocal() as session:
        async with session.begin():
            await set_tenant_context(session, tenant_id)
            yield session


@asynccontextmanager
async def worker_tenant_session(tenant_id: UUID) -> AsyncIterator[AsyncSession]:
    """Open a transaction-scoped worker AsyncSession with app.current_tenant_id set."""
    async with WorkerSessionLocal() as session:
        async with session.begin():
            await set_tenant_context(session, tenant_id)
            yield session


async def get_db() -> AsyncIterator[AsyncSession]:
    """Unscoped app DB session for auth/bootstrap endpoints only."""
    async with AppSessionLocal() as session:
        yield session


async def get_tenant_db(
    tenant_ctx: Annotated[TenantContext, Depends(get_current_tenant_context)],
) -> AsyncIterator[AsyncSession]:
    """Tenant-scoped DB session enforcing PostgreSQL FORCE RLS."""
    async with tenant_session(tenant_ctx.tenant_id) as session:
        yield session
