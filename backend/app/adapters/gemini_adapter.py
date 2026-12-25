from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence
from typing import Any

import numpy as np
from google import genai
from google.genai import types

from app.config import Settings, get_settings


def normalize_l2(vector: Sequence[float]) -> list[float]:
    """L2-normalize an embedding vector so cosine similarity equals dot product."""
    if len(vector) == 0:
        raise ValueError("Cannot L2-normalize an empty vector")
    arr = np.asarray(vector, dtype=np.float64)
    norm = float(np.linalg.norm(arr))
    if norm == 0.0 or not np.isfinite(norm):
        raise ValueError("Cannot L2-normalize a zero-norm or non-finite vector")
    normalized = arr / norm
    return [float(x) for x in normalized.tolist()]


class GeminiEmbedder:
    """Google GenAI embedding adapter with 768d Matryoshka truncation & L2 norm."""

    def __init__(
        self,
        settings: Settings | None = None,
        client: Any | None = None,
    ) -> None:
        cfg = settings or get_settings()
        self._model = cfg.gemini_embedding_model
        self._dim = cfg.gemini_embedding_dim
        self._api_key = cfg.gemini_api_key
        self._client = client

    def _get_client(self) -> Any:
        if self._client is None:
            self._client = genai.Client(api_key=self._api_key)
        return self._client

    def _embed_sync(self, contents: list[str], task_type: str) -> list[list[float]]:
        client = self._get_client()
        config = types.EmbedContentConfig(
            task_type=task_type,
            output_dimensionality=self._dim,
        )
        response = client.models.embed_content(
            model=self._model,
            contents=contents,
            config=config,
        )
        embeddings = response.embeddings
        if not embeddings:
            raise ValueError("Gemini embed_content returned no embeddings")
        return [normalize_l2(item.values) for item in embeddings]

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        return await asyncio.to_thread(self._embed_sync, texts, "RETRIEVAL_DOCUMENT")

    async def embed_query(self, text: str) -> list[float]:
        vectors = await asyncio.to_thread(self._embed_sync, [text], "RETRIEVAL_QUERY")
        return vectors[0]


class GeminiLLM:
    """Google GenAI LLM adapter defaulting to gemini-3.5-flash-lite."""

    def __init__(
        self,
        settings: Settings | None = None,
        client: Any | None = None,
    ) -> None:
        cfg = settings or get_settings()
        self._model = cfg.gemini_llm_model
        self._api_key = cfg.gemini_api_key
        self._client = client

    def _get_client(self) -> Any:
        if self._client is None:
            self._client = genai.Client(api_key=self._api_key)
        return self._client

    def _complete_sync(self, prompt: str) -> str:
        client = self._get_client()
        response = client.models.generate_content(
            model=self._model,
            contents=prompt,
        )
        text: str | None = getattr(response, "text", None)
        return text or ""

    async def complete(self, prompt: str) -> str:
        return await asyncio.to_thread(self._complete_sync, prompt)

    async def stream_answer(
        self,
        system_prompt: str,
        user_prompt: str,
    ) -> AsyncIterator[str]:
        client = self._get_client()
        config = types.GenerateContentConfig(system_instruction=system_prompt)
        stream = await asyncio.to_thread(
            client.models.generate_content_stream,
            model=self._model,
            contents=user_prompt,
            config=config,
        )
        iterator = iter(stream)

        def _next_chunk() -> tuple[bool, str]:
            try:
                chunk = next(iterator)
                return True, getattr(chunk, "text", "") or ""
            except StopIteration:
                return False, ""

        while True:
            has_more, chunk_text = await asyncio.to_thread(_next_chunk)
            if not has_more:
                break
            if chunk_text:
                yield chunk_text
