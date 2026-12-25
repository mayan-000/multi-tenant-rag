from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import text

from app.config import get_settings
from app.main import app
from app.modules.auth.models import Tenant
from app.shared.database import AppSessionLocal, app_engine, tenant_session, worker_engine

get_settings().enable_background_worker = False


@pytest.fixture(autouse=True)
async def _dispose_db_engines() -> AsyncIterator[None]:
    """Dispose pooled asyncpg connections around each test for event-loop isolation."""
    await app_engine.dispose()
    await worker_engine.dispose()
    yield
    await app_engine.dispose()
    await worker_engine.dispose()


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest.fixture
async def create_test_tenant() -> AsyncIterator[Callable[[str | None], Awaitable[Tenant]]]:
    """Create isolated test tenants and clean up all rows after the test."""
    created_ids: list[UUID] = []

    async def _factory(name_prefix: str | None = None) -> Tenant:
        suffix = uuid4().hex[:8]
        prefix = name_prefix or "Test Tenant"
        slug = f"test-{suffix}"
        async with AppSessionLocal() as session:
            tenant = Tenant(name=f"{prefix} {suffix}", slug=slug)
            session.add(tenant)
            await session.commit()
            await session.refresh(tenant)
            created_ids.append(tenant.id)
            return tenant

    yield _factory

    for tid in created_ids:
        async with tenant_session(tid) as scoped:
            await scoped.execute(text("DELETE FROM documents WHERE tenant_id = :tid"), {"tid": tid})
        async with AppSessionLocal() as session:
            await session.execute(
                text("DELETE FROM outbox_events WHERE tenant_id = :tid"), {"tid": tid}
            )
            await session.execute(text("DELETE FROM tenants WHERE id = :tid"), {"tid": tid})
            await session.commit()
