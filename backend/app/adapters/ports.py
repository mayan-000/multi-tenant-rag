from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Literal, Protocol, runtime_checkable
from uuid import UUID

from pydantic import BaseModel


class RerankItem(BaseModel):
    index: int
    score: float


class RerankResult(BaseModel):
    items: list[RerankItem]
    rerank_status: Literal["cohere", "fallback_rrf"]


@runtime_checkable
class EmbedderPort(Protocol):
    async def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    async def embed_query(self, text: str) -> list[float]: ...


@runtime_checkable
class RerankerPort(Protocol):
    async def rerank(
        self,
        query: str,
        documents: list[str],
        top_n: int,
    ) -> RerankResult: ...


@runtime_checkable
class LLMPort(Protocol):
    def stream_answer(
        self,
        system_prompt: str,
        user_prompt: str,
    ) -> AsyncIterator[str]: ...

    async def complete(self, prompt: str) -> str: ...


@runtime_checkable
class StoragePort(Protocol):
    async def put_object(self, key: str, data: bytes, content_type: str) -> None: ...

    async def get_object(self, key: str) -> bytes: ...

    async def delete_object(self, key: str) -> None: ...


@runtime_checkable
class CachePort(Protocol):
    async def get_epoch(self, tenant_id: UUID) -> int: ...

    async def bump_epoch(self, tenant_id: UUID) -> int: ...

    async def get(self, key: str) -> str | None: ...

    async def set(self, key: str, value: str, ttl_seconds: int) -> None: ...
