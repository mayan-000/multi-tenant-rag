from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics.service import TenantMetricsResponse, get_tenant_metrics
from app.shared.database import get_tenant_db
from app.shared.security import TenantContext, get_current_tenant_context

router = APIRouter(prefix="/api/v1/analytics", tags=["analytics"])


@router.get("/metrics", response_model=TenantMetricsResponse)
async def get_metrics(
    ctx: Annotated[TenantContext, Depends(get_current_tenant_context)],
    session: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> TenantMetricsResponse:
    """Return live storage usage, cache/rerank rates, and average latency waterfall."""
    return await get_tenant_metrics(session=session, tenant_id=ctx.tenant_id)
