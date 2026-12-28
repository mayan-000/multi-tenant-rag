from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import text

from app.adapters.cohere_adapter import CohereReranker
from app.adapters.ports import RerankItem, RerankResult
from app.adapters.upstash_adapter import RedisCacheAdapter, build_cache_key, normalize_query
from app.config import Settings
from app.main import app
from app.modules.analytics.service import reset_metrics
from app.modules.auth.models import Tenant
from app.modules.retrieval.hybrid_search import hybrid_search
from app.modules.retrieval.router import (
    get_cache_port,
    get_embedder_port,
    get_llm_port,
    get_reranker_port,
)
from app.shared.database import tenant_session
from app.shared.security import TenantContext, create_access_token

_TOKEN_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def _det_embed(text_value: str, dim: int = 768) -> list[float]:
    vec = [0.0] * dim
    tokens = _TOKEN_RE.findall(text_value.lower()) or ["empty"]
    for tok in tokens:
        digest = hashlib.sha256(tok.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:4], "big") % dim
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def _format_halfvec(vec: list[float]) -> str:
    return "[" + ",".join(f"{float(v):.6f}" for v in vec) + "]"


class _FakeEmbedder:
    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [_det_embed(t) for t in texts]

    async def embed_query(self, text: str) -> list[float]:
        return _det_embed(text)


class _FakeLLM:
    def __init__(self) -> None:
        self.stream_calls = 0

    async def complete(self, prompt: str) -> str:
        return "rewritten standalone query"

    async def stream_answer(
        self,
        system_prompt: str,
        user_prompt: str,
    ) -> AsyncIterator[str]:
        self.stream_calls += 1
        for token in ["Based on ", "your documents [1], ", "Fedwire settles in 45 minutes."]:
            yield token


class _FakeReranker:
    def __init__(self, status: str = "cohere") -> None:
        self._status = status

    async def rerank(
        self,
        query: str,
        documents: list[str],
        top_n: int,
    ) -> RerankResult:
        limit = min(top_n, len(documents))
        items = [RerankItem(index=i, score=round(0.95 - i * 0.1, 4)) for i in range(limit)]
        rerank_status = "fallback_rrf" if self._status == "fallback_rrf" else "cohere"
        return RerankResult(items=items, rerank_status=rerank_status)


class _InMemoryCache:
    """In-memory CachePort for deterministic epoch-invalidation tests."""

    def __init__(self) -> None:
        self._epochs: dict[UUID, int] = {}
        self._store: dict[str, str] = {}

    async def get_epoch(self, tenant_id: UUID) -> int:
        return self._epochs.get(tenant_id, 0)

    async def bump_epoch(self, tenant_id: UUID) -> int:
        next_val = self._epochs.get(tenant_id, 0) + 1
        self._epochs[tenant_id] = next_val
        return next_val

    async def get(self, key: str) -> str | None:
        return self._store.get(key)

    async def set(self, key: str, value: str, ttl_seconds: int) -> None:
        self._store[key] = value


class _FakeRedisClient:
    """Minimal async Redis stub for unit-testing RedisCacheAdapter."""

    def __init__(self) -> None:
        self.kv: dict[str, str] = {}

    async def get(self, key: str) -> str | None:
        return self.kv.get(key)

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        self.kv[key] = value

    async def incr(self, key: str) -> int:
        val = int(self.kv.get(key, "0")) + 1
        self.kv[key] = str(val)
        return val


async def _seed_chunk(
    tenant_id: UUID,
    doc_id: UUID,
    chunk_id: str,
    section_title: str,
    content: str,
    acl_groups: list[str],
    is_deleted: bool = False,
) -> UUID:
    parent_id = uuid4()
    async with tenant_session(tenant_id) as session:
        existing_doc = await session.execute(
            text("SELECT id FROM documents WHERE id = :doc_id"),
            {"doc_id": doc_id},
        )
        if existing_doc.scalar_one_or_none() is None:
            await session.execute(
                text(
                    """
                    INSERT INTO documents (
                        id, tenant_id, title, r2_key, file_hash, acl_groups, status, chunk_count
                    )
                    VALUES (
                        :id, :tenant_id, :title, :r2_key, :file_hash, :acl_groups, 'READY', 1
                    )
                    """
                ),
                {
                    "id": doc_id,
                    "tenant_id": tenant_id,
                    "title": f"Doc {section_title}",
                    "r2_key": f"tenants/{tenant_id}/{doc_id}.md",
                    "file_hash": hashlib.sha256(str(doc_id).encode("utf-8")).hexdigest(),
                    "acl_groups": acl_groups,
                },
            )

        await session.execute(
            text(
                """
                INSERT INTO parent_chunks (
                    id, tenant_id, doc_id, section_title, page_number, content
                )
                VALUES (:id, :tenant_id, :doc_id, :section_title, 1, :content)
                """
            ),
            {
                "id": parent_id,
                "tenant_id": tenant_id,
                "doc_id": doc_id,
                "section_title": section_title,
                "content": f"Full section ({section_title}): {content}",
            },
        )
        await session.execute(
            text(
                """
                INSERT INTO child_chunks (
                    chunk_id, tenant_id, doc_id, parent_id,
                    acl_groups, is_deleted, content, embedding, model_version
                )
                VALUES (
                    :chunk_id, :tenant_id, :doc_id, :parent_id,
                    :acl_groups, :is_deleted, :content,
                    CAST(:embedding AS halfvec(768)), 'test-768d'
                )
                """
            ),
            {
                "chunk_id": chunk_id,
                "tenant_id": tenant_id,
                "doc_id": doc_id,
                "parent_id": parent_id,
                "acl_groups": acl_groups,
                "is_deleted": is_deleted,
                "content": content,
                "embedding": _format_halfvec(_det_embed(content)),
            },
        )
    return parent_id


# ---------------------------------------------------------------------------
# 1. CohereReranker Unit Tests (Success + 429 Fallback)
# ---------------------------------------------------------------------------


async def test_cohere_reranker_success() -> None:
    class _MockCohereClient:
        def rerank(self, model: str, query: str, documents: list[str], top_n: int) -> object:
            return SimpleNamespace(
                results=[
                    SimpleNamespace(index=2, relevance_score=0.98),
                    SimpleNamespace(index=0, relevance_score=0.72),
                ]
            )

    reranker = CohereReranker(
        settings=Settings(cohere_api_key="test-key"),
        client=_MockCohereClient(),
    )
    res = await reranker.rerank(
        query="wire settlement",
        documents=["doc 0", "doc 1", "doc 2"],
        top_n=2,
    )
    assert res.rerank_status == "cohere"
    assert [item.index for item in res.items] == [2, 0]
    assert res.items[0].score == pytest.approx(0.98)


async def test_cohere_reranker_429_fallback_preserves_rrf_order() -> None:
    class _RateLimitError(Exception):
        status_code = 429

    calls = 0

    class _FailingCohereClient:
        def rerank(self, model: str, query: str, documents: list[str], top_n: int) -> object:
            nonlocal calls
            calls += 1
            raise _RateLimitError("429 Too Many Requests")

    reranker = CohereReranker(
        settings=Settings(cohere_api_key="test-key"),
        client=_FailingCohereClient(),
        max_retries=1,
        retry_backoff_seconds=0.01,
    )
    res = await reranker.rerank(
        query="wire settlement",
        documents=["rrf-0", "rrf-1", "rrf-2", "rrf-3"],
        top_n=3,
    )
    assert calls == 2  # 1 initial attempt + 1 bounded retry
    assert res.rerank_status == "fallback_rrf"
    assert [item.index for item in res.items] == [0, 1, 2]


async def test_cohere_reranker_empty_api_key_falls_back() -> None:
    reranker = CohereReranker(settings=Settings(cohere_api_key=""))
    res = await reranker.rerank(query="test", documents=["a", "b"], top_n=2)
    assert res.rerank_status == "fallback_rrf"
    assert [item.index for item in res.items] == [0, 1]


# ---------------------------------------------------------------------------
# 2. Cache Key Normalization, ACL Isolation & Epoch Invalidation
# ---------------------------------------------------------------------------


async def test_cache_key_normalization_acl_and_epoch_invalidation() -> None:
    tid = uuid4()
    assert normalize_query("  What   is   ERR-4092? \n ") == "what is err-4092?"

    key_a = build_cache_key(tid, 0, ["finance", "general"], "  What is   ERR-4092? ")
    key_b = build_cache_key(tid, 0, ["general", "finance", "general"], "what is err-4092?")
    assert key_a == key_b

    key_diff_acl = build_cache_key(tid, 0, ["general"], "what is err-4092?")
    assert key_diff_acl != key_a

    adapter = RedisCacheAdapter(client=_FakeRedisClient())
    assert await adapter.get_epoch(tid) == 0
    await adapter.set(key_a, "cached-answer", ttl_seconds=60)
    assert await adapter.get(key_a) == "cached-answer"

    new_epoch = await adapter.bump_epoch(tid)
    assert new_epoch == 1
    key_next_epoch = build_cache_key(tid, new_epoch, ["general", "finance"], "what is err-4092?")
    assert key_next_epoch != key_a
    assert await adapter.get(key_next_epoch) is None


# ---------------------------------------------------------------------------
# 3. Live Postgres 17 Hybrid Search: RRF, FORCE RLS, ACL &&, is_deleted
# ---------------------------------------------------------------------------


async def test_hybrid_search_rls_acl_and_soft_delete(
    create_test_tenant: Callable[[str | None], Awaitable[Tenant]],
) -> None:
    tenant_a = await create_test_tenant("Hybrid Tenant A")
    tenant_b = await create_test_tenant("Hybrid Tenant B")

    doc_a = uuid4()
    doc_b = uuid4()

    await _seed_chunk(
        tenant_id=tenant_a.id,
        doc_id=doc_a,
        chunk_id="chunk_general",
        section_title="General Wire Policy",
        content="Domestic Fedwire settlement completes in 45 minutes under WIRE-SLA-901.",
        acl_groups=["general"],
    )
    await _seed_chunk(
        tenant_id=tenant_a.id,
        doc_id=doc_a,
        chunk_id="chunk_finance_only",
        section_title="Executive Treasury Fees",
        content="Executive Fedwire treasury rebate schedule and WIRE-SLA-901 fee waiver.",
        acl_groups=["finance"],
    )
    await _seed_chunk(
        tenant_id=tenant_a.id,
        doc_id=doc_a,
        chunk_id="chunk_deleted",
        section_title="Obsolete Wire Policy",
        content="Deleted Fedwire settlement rule WIRE-SLA-901 must never appear.",
        acl_groups=["general"],
        is_deleted=True,
    )
    await _seed_chunk(
        tenant_id=tenant_b.id,
        doc_id=doc_b,
        chunk_id="chunk_tenant_b",
        section_title="Tenant B Secret Wire",
        content="Tenant B confidential Fedwire WIRE-SLA-901 instructions.",
        acl_groups=["general"],
    )

    query = "Fedwire settlement WIRE-SLA-901"
    q_emb = _det_embed(query)

    # Viewer with only ["general"] in Tenant A sees only chunk_general
    async with tenant_session(tenant_a.id) as session:
        chunks, dense_cnt, sparse_cnt = await hybrid_search(
            session=session,
            query_text=query,
            query_embedding=q_emb,
            user_acl_groups=["general"],
        )
    chunk_ids = [c.chunk_id for c in chunks]
    assert chunk_ids == ["chunk_general"]
    assert dense_cnt == 1
    assert sparse_cnt == 1
    assert chunks[0].dense_rank == 1
    assert chunks[0].sparse_rank == 1
    assert chunks[0].rrf_score > 0.0

    # Finance user in Tenant A sees both general and finance chunks, still excludes deleted & B
    async with tenant_session(tenant_a.id) as session:
        fin_chunks, _, _ = await hybrid_search(
            session=session,
            query_text=query,
            query_embedding=q_emb,
            user_acl_groups=["general", "finance"],
        )
    fin_ids = {c.chunk_id for c in fin_chunks}
    assert fin_ids == {"chunk_general", "chunk_finance_only"}

    # Tenant B user sees only Tenant B's chunk (strict FORCE RLS)
    async with tenant_session(tenant_b.id) as session:
        b_chunks, _, _ = await hybrid_search(
            session=session,
            query_text=query,
            query_embedding=q_emb,
            user_acl_groups=["general"],
        )
    assert [c.chunk_id for c in b_chunks] == ["chunk_tenant_b"]


# ---------------------------------------------------------------------------
# 4. API Tests: /chat, /chat/stream, Epoch Cache Invalidation, /analytics/metrics
# ---------------------------------------------------------------------------


async def test_retrieval_chat_stream_cache_and_analytics_api(
    client: httpx.AsyncClient,
    create_test_tenant: Callable[[str | None], Awaitable[Tenant]],
) -> None:
    reset_metrics()
    tenant = await create_test_tenant("API Retrieval Tenant")
    doc_id = uuid4()
    await _seed_chunk(
        tenant_id=tenant.id,
        doc_id=doc_id,
        chunk_id="api_chunk_1",
        section_title="Fedwire SLA",
        content="Acme FinTech guarantees Fedwire settlement within 45 minutes.",
        acl_groups=["general"],
    )

    fake_embedder = _FakeEmbedder()
    fake_llm = _FakeLLM()
    fake_reranker = _FakeReranker(status="fallback_rrf")
    fake_cache = _InMemoryCache()

    app.dependency_overrides[get_embedder_port] = lambda: fake_embedder
    app.dependency_overrides[get_llm_port] = lambda: fake_llm
    app.dependency_overrides[get_reranker_port] = lambda: fake_reranker
    app.dependency_overrides[get_cache_port] = lambda: fake_cache

    token = create_access_token(
        TenantContext(
            user_id=uuid4(),
            tenant_id=tenant.id,
            role="viewer",
            acl_groups=["general"],
        )
    )
    headers = {"Authorization": f"Bearer {token}"}

    try:
        # 1st call: cache miss -> runs hybrid search + rerank + LLM
        r1 = await client.post(
            "/api/v1/retrieval/chat",
            json={"query": "How fast does Fedwire settle?", "top_k": 4},
            headers=headers,
        )
        assert r1.status_code == 200
        body1 = r1.json()
        assert body1["trace"]["cache_hit"] is False
        assert body1["trace"]["rerank_status"] == "fallback_rrf"
        assert len(body1["citations"]) == 1
        assert body1["citations"][0]["parent_content"] is not None
        assert "45 minutes" in body1["answer"]
        assert fake_llm.stream_calls == 1

        # 2nd identical call: cache hit -> zero additional LLM calls
        r2 = await client.post(
            "/api/v1/retrieval/chat",
            json={"query": "  how fast does   Fedwire settle? ", "top_k": 4},
            headers=headers,
        )
        assert r2.status_code == 200
        body2 = r2.json()
        assert body2["trace"]["cache_hit"] is True
        assert body2["trace"]["rerank_status"] == "cache"
        assert fake_llm.stream_calls == 1

        # Bump cache epoch -> next call is a cache miss again
        await fake_cache.bump_epoch(tenant.id)
        r3 = await client.post(
            "/api/v1/retrieval/chat",
            json={"query": "How fast does Fedwire settle?", "top_k": 4},
            headers=headers,
        )
        assert r3.status_code == 200
        body3 = r3.json()
        assert body3["trace"]["cache_hit"] is False
        assert fake_llm.stream_calls == 2

        # SSE streaming endpoint: parse event: trace, event: token, event: done
        r_stream = await client.post(
            "/api/v1/retrieval/chat/stream",
            json={"query": "What is the Fedwire settlement SLA?", "top_k": 4},
            headers=headers,
        )
        assert r_stream.status_code == 200
        assert "text/event-stream" in r_stream.headers["content-type"]

        events: list[tuple[str, dict[str, object]]] = []
        current_event = ""
        for line in r_stream.text.splitlines():
            if line.startswith("event: "):
                current_event = line.removeprefix("event: ").strip()
            elif line.startswith("data: "):
                payload = json.loads(line.removeprefix("data: ").strip())
                events.append((current_event, payload))

        event_names = [name for name, _ in events]
        assert event_names[0] == "trace"
        assert "token" in event_names
        assert event_names[-1] == "done"

        # Analytics metrics endpoint
        r_metrics = await client.get("/api/v1/analytics/metrics", headers=headers)
        assert r_metrics.status_code == 200
        metrics = r_metrics.json()
        assert metrics["active_documents"] == 1
        assert metrics["parent_chunks"] == 1
        assert metrics["active_child_chunks"] == 1
        assert metrics["max_docs"] == 10
        assert metrics["total_queries"] == 4
        assert metrics["cache_hits"] == 1
        assert metrics["cache_hit_rate"] == pytest.approx(0.25)
        assert metrics["rerank_fallbacks"] == 3
        assert metrics["rerank_fallback_rate"] == pytest.approx(1.0)
        assert metrics["avg_latency_ms"]["total_ms"] >= 0.0
    finally:
        app.dependency_overrides.clear()
        reset_metrics()
