from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.cohere_adapter import CohereReranker
from app.adapters.gemini_adapter import GeminiEmbedder, GeminiLLM
from app.adapters.ports import CachePort, EmbedderPort, LLMPort, RerankerPort
from app.adapters.upstash_adapter import RedisCacheAdapter
from app.modules.retrieval.pipeline import RetrievalPipeline
from app.modules.retrieval.schemas import ChatRequest, ChatResponse
from app.shared.database import get_tenant_db
from app.shared.rate_limit import rate_limit
from app.shared.security import TenantContext, get_current_tenant_context

router = APIRouter(prefix="/api/v1/retrieval", tags=["retrieval"])
logger = logging.getLogger(__name__)


def get_embedder_port() -> EmbedderPort:
    return GeminiEmbedder()


def get_reranker_port() -> RerankerPort:
    return CohereReranker()


def get_llm_port() -> LLMPort:
    return GeminiLLM()


def get_cache_port() -> CachePort:
    return RedisCacheAdapter()


@router.post(
    "/chat",
    response_model=ChatResponse,
    dependencies=[Depends(rate_limit("chat", max_requests=30, window_seconds=60))],
)
async def chat(
    req: ChatRequest,
    ctx: Annotated[TenantContext, Depends(get_current_tenant_context)],
    session: Annotated[AsyncSession, Depends(get_tenant_db)],
    embedder: Annotated[EmbedderPort, Depends(get_embedder_port)],
    reranker: Annotated[RerankerPort, Depends(get_reranker_port)],
    llm: Annotated[LLMPort, Depends(get_llm_port)],
    cache: Annotated[CachePort, Depends(get_cache_port)],
) -> ChatResponse:
    """Execute hybrid search, reranking, caching, and grounded answer generation."""
    pipeline = RetrievalPipeline(
        embedder=embedder,
        reranker=reranker,
        llm=llm,
        cache=cache,
    )
    return await pipeline.run_chat(session=session, ctx=ctx, req=req)


@router.post(
    "/chat/stream",
    dependencies=[Depends(rate_limit("chat_stream", max_requests=30, window_seconds=60))],
)
async def chat_stream(
    req: ChatRequest,
    ctx: Annotated[TenantContext, Depends(get_current_tenant_context)],
    session: Annotated[AsyncSession, Depends(get_tenant_db)],
    embedder: Annotated[EmbedderPort, Depends(get_embedder_port)],
    reranker: Annotated[RerankerPort, Depends(get_reranker_port)],
    llm: Annotated[LLMPort, Depends(get_llm_port)],
    cache: Annotated[CachePort, Depends(get_cache_port)],
) -> StreamingResponse:
    """Stream SSE events (`trace`, `token`, `done`) for grounded RAG chat."""
    pipeline = RetrievalPipeline(
        embedder=embedder,
        reranker=reranker,
        llm=llm,
        cache=cache,
    )

    async def _event_generator() -> AsyncIterator[str]:
        try:
            async for event_name, payload in pipeline.stream_chat(
                session=session, ctx=ctx, req=req
            ):
                yield f"event: {event_name}\ndata: {json.dumps(payload)}\n\n"
        except Exception as exc:
            logger.exception("Error while streaming chat response")
            yield f"event: error\ndata: {json.dumps({'detail': str(exc)})}\n\n"

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
