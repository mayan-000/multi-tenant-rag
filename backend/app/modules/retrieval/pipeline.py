from __future__ import annotations

import time
from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.ports import CachePort, EmbedderPort, LLMPort, RerankerPort
from app.adapters.upstash_adapter import build_cache_key
from app.modules.analytics.service import record_query_event
from app.modules.retrieval.hybrid_search import fetch_parent_sections, hybrid_search
from app.modules.retrieval.schemas import (
    ChatMessage,
    ChatRequest,
    ChatResponse,
    PipelineTrace,
    RetrievedChunk,
)
from app.shared.security import TenantContext

NO_RESULTS_FALLBACK = "I could not find relevant information in your authorized documents."
CACHE_TTL_SECONDS = 3600

SYSTEM_PROMPT = (
    "You are an enterprise knowledge assistant. Answer the user's question strictly "
    "using the provided numbered context excerpts. Cite supporting excerpts inline "
    "using bracketed numbers like [1], [2]. If the context does not contain enough "
    "information to answer accurately, say so clearly without fabricating facts."
)


def _estimate_tokens(text_value: str) -> int:
    if not text_value:
        return 0
    return max(1, len(text_value) // 4)


def _build_rewrite_prompt(history: list[ChatMessage], query: str) -> str:
    turns = "\n".join(f"{msg.role.upper()}: {msg.content}" for msg in history[-6:])
    return (
        "Rewrite the follow-up question into a concise standalone search query using "
        "the conversation history. Return ONLY the rewritten query text.\n\n"
        f"Conversation history:\n{turns}\n\n"
        f"Follow-up question: {query}\n"
        "Standalone query:"
    )


def _build_grounded_user_prompt(query: str, chunks: list[RetrievedChunk]) -> str:
    context_blocks: list[str] = []
    for idx, chunk in enumerate(chunks, start=1):
        header_parts = [f"[{idx}]"]
        if chunk.section_title:
            header_parts.append(f"Section: {chunk.section_title}")
        if chunk.page_number is not None:
            header_parts.append(f"Page: {chunk.page_number}")
        header = " | ".join(header_parts)
        body = chunk.parent_content or chunk.content
        context_blocks.append(f"{header}\n{body}")

    context_str = "\n\n---\n\n".join(context_blocks)
    return (
        f"Context excerpts:\n{context_str}\n\n"
        f"Question: {query}\n\n"
        "Answer with inline citations [1], [2], etc.:"
    )


class RetrievalPipeline:
    """End-to-end hybrid retrieval, rerank, parent expansion, caching, and generation."""

    def __init__(
        self,
        embedder: EmbedderPort,
        reranker: RerankerPort,
        llm: LLMPort,
        cache: CachePort | None = None,
    ) -> None:
        self._embedder = embedder
        self._reranker = reranker
        self._llm = llm
        self._cache = cache

    async def _maybe_get_cached(
        self,
        ctx: TenantContext,
        req: ChatRequest,
    ) -> tuple[str | None, ChatResponse | None]:
        if self._cache is None or req.history:
            return None, None

        epoch = await self._cache.get_epoch(ctx.tenant_id)
        cache_key = build_cache_key(ctx.tenant_id, epoch, ctx.acl_groups, req.query)
        cached_raw = await self._cache.get(cache_key)
        if not cached_raw:
            return cache_key, None

        try:
            cached = ChatResponse.model_validate_json(cached_raw)
            return cache_key, cached
        except Exception:
            return cache_key, None

    async def _rewrite_query(self, req: ChatRequest) -> str:
        if not req.history:
            return req.query
        try:
            rewritten = (await self._llm.complete(_build_rewrite_prompt(req.history, req.query)))
            cleaned = rewritten.strip().strip('"').strip("'")
            return cleaned if cleaned else req.query
        except Exception:
            return req.query

    async def _retrieve_and_rerank(
        self,
        session: AsyncSession,
        ctx: TenantContext,
        req: ChatRequest,
        cache_key: str | None,
    ) -> tuple[list[RetrievedChunk], PipelineTrace]:
        rewritten_query = await self._rewrite_query(req)

        t_embed = time.perf_counter()
        query_embedding = await self._embedder.embed_query(rewritten_query)
        embed_ms = round((time.perf_counter() - t_embed) * 1000.0, 2)

        t_search = time.perf_counter()
        rrf_chunks, dense_count, sparse_count = await hybrid_search(
            session=session,
            query_text=rewritten_query,
            query_embedding=query_embedding,
            user_acl_groups=ctx.acl_groups,
        )
        search_ms = round((time.perf_counter() - t_search) * 1000.0, 2)

        if not rrf_chunks:
            trace = PipelineTrace(
                cache_hit=False,
                cache_key=cache_key,
                rewritten_query=rewritten_query,
                rerank_status="fallback_rrf",
                dense_candidates=dense_count,
                sparse_candidates=sparse_count,
                rrf_candidates=0,
                timings_ms={
                    "embed_ms": embed_ms,
                    "search_ms": search_ms,
                    "rerank_ms": 0.0,
                    "llm_ms": 0.0,
                },
            )
            return [], trace

        t_rerank = time.perf_counter()
        rerank_result = await self._reranker.rerank(
            query=rewritten_query,
            documents=[chunk.content for chunk in rrf_chunks],
            top_n=req.top_k,
        )
        rerank_ms = round((time.perf_counter() - t_rerank) * 1000.0, 2)

        selected: list[RetrievedChunk] = []
        for item in rerank_result.items:
            if 0 <= item.index < len(rrf_chunks):
                chunk = rrf_chunks[item.index].model_copy(update={"rerank_score": item.score})
                selected.append(chunk)

        parent_map = await fetch_parent_sections(
            session=session,
            parent_ids=[c.parent_id for c in selected],
        )
        enriched: list[RetrievedChunk] = []
        for chunk in selected:
            parent_info = parent_map.get(chunk.parent_id)
            if parent_info is not None:
                sec_title, page_num, parent_content = parent_info
                enriched.append(
                    chunk.model_copy(
                        update={
                            "section_title": sec_title or chunk.section_title,
                            "page_number": (
                                page_num if page_num is not None else chunk.page_number
                            ),
                            "parent_content": parent_content,
                        }
                    )
                )
            else:
                enriched.append(chunk)

        trace = PipelineTrace(
            cache_hit=False,
            cache_key=cache_key,
            rewritten_query=rewritten_query,
            rerank_status=rerank_result.rerank_status,
            dense_candidates=dense_count,
            sparse_candidates=sparse_count,
            rrf_candidates=len(rrf_chunks),
            timings_ms={
                "embed_ms": embed_ms,
                "search_ms": search_ms,
                "rerank_ms": rerank_ms,
            },
        )
        return enriched, trace

    async def run_chat(
        self,
        session: AsyncSession,
        ctx: TenantContext,
        req: ChatRequest,
    ) -> ChatResponse:
        t_total = time.perf_counter()
        cache_key, cached = await self._maybe_get_cached(ctx, req)
        if cached is not None:
            total_ms = round((time.perf_counter() - t_total) * 1000.0, 2)
            hit_trace = cached.trace.model_copy(
                update={
                    "cache_hit": True,
                    "cache_key": cache_key,
                    "rerank_status": "cache",
                    "timings_ms": {
                        "embed_ms": 0.0,
                        "search_ms": 0.0,
                        "rerank_ms": 0.0,
                        "llm_ms": 0.0,
                        "total_ms": total_ms,
                    },
                }
            )
            response = cached.model_copy(update={"trace": hit_trace})
            record_query_event(
                tenant_id=ctx.tenant_id,
                cache_hit=True,
                rerank_status="cache",
                timings_ms=hit_trace.timings_ms,
                prompt_tokens_est=0,
                completion_tokens_est=0,
            )
            return response

        citations, trace = await self._retrieve_and_rerank(session, ctx, req, cache_key)
        if not citations:
            total_ms = round((time.perf_counter() - t_total) * 1000.0, 2)
            trace.timings_ms["llm_ms"] = 0.0
            trace.timings_ms["total_ms"] = total_ms
            response = ChatResponse(
                answer=NO_RESULTS_FALLBACK,
                citations=[],
                trace=trace,
            )
            record_query_event(
                tenant_id=ctx.tenant_id,
                cache_hit=False,
                rerank_status=trace.rerank_status,
                timings_ms=trace.timings_ms,
                prompt_tokens_est=_estimate_tokens(req.query),
                completion_tokens_est=_estimate_tokens(NO_RESULTS_FALLBACK),
            )
            return response

        user_prompt = _build_grounded_user_prompt(trace.rewritten_query, citations)
        t_llm = time.perf_counter()
        chunks_out: list[str] = []
        async for token in self._llm.stream_answer(SYSTEM_PROMPT, user_prompt):
            chunks_out.append(token)
        llm_ms = round((time.perf_counter() - t_llm) * 1000.0, 2)
        total_ms = round((time.perf_counter() - t_total) * 1000.0, 2)

        answer = "".join(chunks_out).strip() or NO_RESULTS_FALLBACK
        trace.timings_ms["llm_ms"] = llm_ms
        trace.timings_ms["total_ms"] = total_ms

        response = ChatResponse(answer=answer, citations=citations, trace=trace)

        if self._cache is not None and cache_key is not None and not req.history:
            await self._cache.set(
                cache_key,
                response.model_dump_json(),
                ttl_seconds=CACHE_TTL_SECONDS,
            )

        record_query_event(
            tenant_id=ctx.tenant_id,
            cache_hit=False,
            rerank_status=trace.rerank_status,
            timings_ms=trace.timings_ms,
            prompt_tokens_est=_estimate_tokens(SYSTEM_PROMPT + user_prompt),
            completion_tokens_est=_estimate_tokens(answer),
        )
        return response

    async def stream_chat(
        self,
        session: AsyncSession,
        ctx: TenantContext,
        req: ChatRequest,
    ) -> AsyncIterator[tuple[str, dict[str, Any]]]:
        t_total = time.perf_counter()
        cache_key, cached = await self._maybe_get_cached(ctx, req)
        if cached is not None:
            total_ms = round((time.perf_counter() - t_total) * 1000.0, 2)
            hit_trace = cached.trace.model_copy(
                update={
                    "cache_hit": True,
                    "cache_key": cache_key,
                    "rerank_status": "cache",
                    "timings_ms": {
                        "embed_ms": 0.0,
                        "search_ms": 0.0,
                        "rerank_ms": 0.0,
                        "llm_ms": 0.0,
                        "total_ms": total_ms,
                    },
                }
            )
            record_query_event(
                tenant_id=ctx.tenant_id,
                cache_hit=True,
                rerank_status="cache",
                timings_ms=hit_trace.timings_ms,
                prompt_tokens_est=0,
                completion_tokens_est=0,
            )
            yield (
                "trace",
                {
                    "trace": hit_trace.model_dump(mode="json"),
                    "citations": [c.model_dump(mode="json") for c in cached.citations],
                },
            )
            yield ("token", {"text": cached.answer})
            yield (
                "done",
                {
                    "answer": cached.answer,
                    "trace": hit_trace.model_dump(mode="json"),
                },
            )
            return

        citations, trace = await self._retrieve_and_rerank(session, ctx, req, cache_key)
        yield (
            "trace",
            {
                "trace": trace.model_dump(mode="json"),
                "citations": [c.model_dump(mode="json") for c in citations],
            },
        )

        if not citations:
            total_ms = round((time.perf_counter() - t_total) * 1000.0, 2)
            trace.timings_ms["llm_ms"] = 0.0
            trace.timings_ms["total_ms"] = total_ms
            record_query_event(
                tenant_id=ctx.tenant_id,
                cache_hit=False,
                rerank_status=trace.rerank_status,
                timings_ms=trace.timings_ms,
                prompt_tokens_est=_estimate_tokens(req.query),
                completion_tokens_est=_estimate_tokens(NO_RESULTS_FALLBACK),
            )
            yield ("token", {"text": NO_RESULTS_FALLBACK})
            yield (
                "done",
                {
                    "answer": NO_RESULTS_FALLBACK,
                    "trace": trace.model_dump(mode="json"),
                },
            )
            return

        user_prompt = _build_grounded_user_prompt(trace.rewritten_query, citations)
        t_llm = time.perf_counter()
        chunks_out: list[str] = []
        async for token in self._llm.stream_answer(SYSTEM_PROMPT, user_prompt):
            chunks_out.append(token)
            yield ("token", {"text": token})
        llm_ms = round((time.perf_counter() - t_llm) * 1000.0, 2)
        total_ms = round((time.perf_counter() - t_total) * 1000.0, 2)

        answer = "".join(chunks_out).strip() or NO_RESULTS_FALLBACK
        trace.timings_ms["llm_ms"] = llm_ms
        trace.timings_ms["total_ms"] = total_ms

        response = ChatResponse(answer=answer, citations=citations, trace=trace)
        if self._cache is not None and cache_key is not None and not req.history:
            await self._cache.set(
                cache_key,
                response.model_dump_json(),
                ttl_seconds=CACHE_TTL_SECONDS,
            )

        record_query_event(
            tenant_id=ctx.tenant_id,
            cache_hit=False,
            rerank_status=trace.rerank_status,
            timings_ms=trace.timings_ms,
            prompt_tokens_est=_estimate_tokens(SYSTEM_PROMPT + user_prompt),
            completion_tokens_est=_estimate_tokens(answer),
        )
        yield (
            "done",
            {
                "answer": answer,
                "trace": trace.model_dump(mode="json"),
            },
        )
