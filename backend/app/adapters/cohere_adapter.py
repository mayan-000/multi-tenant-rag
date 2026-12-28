from __future__ import annotations

import asyncio
from typing import Any

import cohere

from app.adapters.ports import RerankItem, RerankResult
from app.config import Settings, get_settings


def _is_transient_error(exc: Exception) -> bool:
    """Return True for transient network/timeout/429/5xx errors worth retrying once."""
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError, ConnectionError, OSError)):
        return True
    status_code = getattr(exc, "status_code", None)
    if isinstance(status_code, int) and (status_code == 429 or status_code >= 500):
        return True
    return False


def _fallback_rrf_result(doc_count: int, top_n: int) -> RerankResult:
    limit = max(0, min(doc_count, top_n))
    items = [
        RerankItem(index=idx, score=round(1.0 / (idx + 1), 6))
        for idx in range(limit)
    ]
    return RerankResult(items=items, rerank_status="fallback_rrf")


class CohereReranker:
    """Cohere rerank-v3.5 adapter with timeout, bounded retry, and automatic RRF fallback."""

    def __init__(
        self,
        settings: Settings | None = None,
        client: Any | None = None,
        timeout_seconds: float = 5.0,
        max_retries: int = 1,
        retry_backoff_seconds: float = 0.2,
    ) -> None:
        cfg = settings or get_settings()
        self._api_key = cfg.cohere_api_key
        self._model = cfg.cohere_rerank_model
        self._client = client
        self._timeout_seconds = timeout_seconds
        self._max_retries = max(0, max_retries)
        self._retry_backoff_seconds = retry_backoff_seconds

    def _get_client(self) -> Any:
        if self._client is None:
            self._client = cohere.ClientV2(api_key=self._api_key)
        return self._client

    def _rerank_sync(self, query: str, documents: list[str], top_n: int) -> Any:
        client = self._get_client()
        return client.rerank(
            model=self._model,
            query=query,
            documents=documents,
            top_n=top_n,
        )

    async def rerank(
        self,
        query: str,
        documents: list[str],
        top_n: int,
    ) -> RerankResult:
        if not documents or top_n <= 0:
            return RerankResult(items=[], rerank_status="fallback_rrf")

        effective_top_n = min(top_n, len(documents))

        if self._client is None and not self._api_key:
            return _fallback_rrf_result(len(documents), effective_top_n)

        attempts = self._max_retries + 1
        for attempt in range(attempts):
            try:
                response = await asyncio.wait_for(
                    asyncio.to_thread(self._rerank_sync, query, documents, effective_top_n),
                    timeout=self._timeout_seconds,
                )
                raw_results = getattr(response, "results", None) or []
                items = [
                    RerankItem(
                        index=int(item.index),
                        score=float(item.relevance_score),
                    )
                    for item in raw_results
                    if 0 <= int(item.index) < len(documents)
                ]
                if not items:
                    return _fallback_rrf_result(len(documents), effective_top_n)
                return RerankResult(items=items, rerank_status="cohere")
            except Exception as exc:
                if attempt < attempts - 1 and _is_transient_error(exc):
                    await asyncio.sleep(self._retry_backoff_seconds)
                    continue
                return _fallback_rrf_result(len(documents), effective_top_n)

        return _fallback_rrf_result(len(documents), effective_top_n)
