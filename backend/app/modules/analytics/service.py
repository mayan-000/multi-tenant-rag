from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


class StageLatencyWaterfall(BaseModel):
    embed_ms: float = 0.0
    search_ms: float = 0.0
    rerank_ms: float = 0.0
    llm_ms: float = 0.0
    total_ms: float = 0.0


class TenantMetricsResponse(BaseModel):
    tenant_id: UUID
    active_documents: int
    max_docs: int
    parent_chunks: int
    active_child_chunks: int
    total_queries: int
    cache_hits: int
    cache_hit_rate: float
    rerank_fallbacks: int
    rerank_fallback_rate: float
    estimated_prompt_tokens: int
    estimated_completion_tokens: int
    avg_latency_ms: StageLatencyWaterfall


@dataclass
class _TenantTelemetry:
    total_queries: int = 0
    cache_hits: int = 0
    rerank_calls: int = 0
    rerank_fallbacks: int = 0
    prompt_tokens_est: int = 0
    completion_tokens_est: int = 0
    stage_totals: dict[str, float] = field(
        default_factory=lambda: {
            "embed_ms": 0.0,
            "search_ms": 0.0,
            "rerank_ms": 0.0,
            "llm_ms": 0.0,
            "total_ms": 0.0,
        }
    )


_METRICS_STORE: dict[UUID, _TenantTelemetry] = defaultdict(_TenantTelemetry)


def reset_metrics() -> None:
    """Clear in-memory telemetry counters (intended for tests)."""
    _METRICS_STORE.clear()


def record_query_event(
    tenant_id: UUID,
    cache_hit: bool,
    rerank_status: Literal["cohere", "fallback_rrf", "cache"],
    timings_ms: dict[str, float],
    prompt_tokens_est: int,
    completion_tokens_est: int,
) -> None:
    """Record a single query event into the per-tenant telemetry store."""
    stats = _METRICS_STORE[tenant_id]
    stats.total_queries += 1
    if cache_hit:
        stats.cache_hits += 1
    if rerank_status != "cache":
        stats.rerank_calls += 1
        if rerank_status == "fallback_rrf":
            stats.rerank_fallbacks += 1

    stats.prompt_tokens_est += max(0, prompt_tokens_est)
    stats.completion_tokens_est += max(0, completion_tokens_est)

    for stage in ("embed_ms", "search_ms", "rerank_ms", "llm_ms", "total_ms"):
        stats.stage_totals[stage] += float(timings_ms.get(stage, 0.0))


async def get_tenant_metrics(
    session: AsyncSession,
    tenant_id: UUID,
) -> TenantMetricsResponse:
    """Aggregate live RLS-scoped storage counts with per-tenant query telemetry."""
    tenant_row = await session.execute(
        text("SELECT max_docs FROM tenants WHERE id = :tenant_id"),
        {"tenant_id": tenant_id},
    )
    max_docs = int(tenant_row.scalar_one_or_none() or 10)

    docs_row = await session.execute(
        text("SELECT COUNT(*) FROM documents WHERE deleted_at IS NULL")
    )
    active_documents = int(docs_row.scalar_one() or 0)

    parents_row = await session.execute(text("SELECT COUNT(*) FROM parent_chunks"))
    parent_chunks = int(parents_row.scalar_one() or 0)

    children_row = await session.execute(
        text("SELECT COUNT(*) FROM child_chunks WHERE is_deleted = false")
    )
    active_child_chunks = int(children_row.scalar_one() or 0)

    stats = _METRICS_STORE.get(tenant_id)
    if stats is None or stats.total_queries == 0:
        return TenantMetricsResponse(
            tenant_id=tenant_id,
            active_documents=active_documents,
            max_docs=max_docs,
            parent_chunks=parent_chunks,
            active_child_chunks=active_child_chunks,
            total_queries=0,
            cache_hits=0,
            cache_hit_rate=0.0,
            rerank_fallbacks=0,
            rerank_fallback_rate=0.0,
            estimated_prompt_tokens=0,
            estimated_completion_tokens=0,
            avg_latency_ms=StageLatencyWaterfall(),
        )

    q_count = stats.total_queries
    cache_hit_rate = round(stats.cache_hits / q_count, 4)
    rerank_fallback_rate = (
        round(stats.rerank_fallbacks / stats.rerank_calls, 4)
        if stats.rerank_calls > 0
        else 0.0
    )

    avg_latency = StageLatencyWaterfall(
        embed_ms=round(stats.stage_totals["embed_ms"] / q_count, 2),
        search_ms=round(stats.stage_totals["search_ms"] / q_count, 2),
        rerank_ms=round(stats.stage_totals["rerank_ms"] / q_count, 2),
        llm_ms=round(stats.stage_totals["llm_ms"] / q_count, 2),
        total_ms=round(stats.stage_totals["total_ms"] / q_count, 2),
    )

    return TenantMetricsResponse(
        tenant_id=tenant_id,
        active_documents=active_documents,
        max_docs=max_docs,
        parent_chunks=parent_chunks,
        active_child_chunks=active_child_chunks,
        total_queries=q_count,
        cache_hits=stats.cache_hits,
        cache_hit_rate=cache_hit_rate,
        rerank_fallbacks=stats.rerank_fallbacks,
        rerank_fallback_rate=rerank_fallback_rate,
        estimated_prompt_tokens=stats.prompt_tokens_est,
        estimated_completion_tokens=stats.completion_tokens_est,
        avg_latency_ms=avg_latency,
    )
