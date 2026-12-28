from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    query: str = Field(..., min_length=1)
    history: list[ChatMessage] = Field(default_factory=list)
    top_k: int = Field(default=4, ge=1, le=10)


class RetrievedChunk(BaseModel):
    chunk_id: str
    parent_id: UUID
    doc_id: UUID
    section_title: str | None = None
    page_number: int | None = None
    content: str
    parent_content: str | None = None
    dense_rank: int | None = None
    sparse_rank: int | None = None
    rrf_score: float = 0.0
    rerank_score: float | None = None


class PipelineTrace(BaseModel):
    cache_hit: bool
    cache_key: str | None = None
    rewritten_query: str
    rerank_status: Literal["cohere", "fallback_rrf", "cache"]
    dense_candidates: int = 0
    sparse_candidates: int = 0
    rrf_candidates: int = 0
    timings_ms: dict[str, float] = Field(default_factory=dict)


class ChatResponse(BaseModel):
    answer: str
    citations: list[RetrievedChunk]
    trace: PipelineTrace
