from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pytest

from app.adapters.gemini_adapter import GeminiEmbedder, normalize_l2
from app.adapters.ports import EmbedderPort


def test_normalize_l2_unit_norm_and_768d() -> None:
    raw = [float((i % 13) + 1) for i in range(768)]
    normalized = normalize_l2(raw)
    assert len(normalized) == 768
    norm = float(np.linalg.norm(np.asarray(normalized, dtype=np.float64)))
    assert norm == pytest.approx(1.0, abs=1e-5)


def test_normalize_l2_rejects_empty_and_zero_vectors() -> None:
    with pytest.raises(ValueError):
        normalize_l2([])
    with pytest.raises(ValueError):
        normalize_l2([0.0] * 768)


@dataclass
class _FakeEmbeddingItem:
    values: list[float]


@dataclass
class _FakeEmbedResponse:
    embeddings: list[_FakeEmbeddingItem]


class _FakeModelsAPI:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def embed_content(
        self,
        *,
        model: str,
        contents: list[str],
        config: Any,
    ) -> _FakeEmbedResponse:
        self.calls.append({"model": model, "contents": contents, "config": config})
        dim = int(config.output_dimensionality)
        items = [
            _FakeEmbeddingItem(values=[float((idx + 1) * ((i % 7) + 1)) for i in range(dim)])
            for idx in range(len(contents))
        ]
        return _FakeEmbedResponse(embeddings=items)


class _FakeGenAIClient:
    def __init__(self) -> None:
        self.models = _FakeModelsAPI()


async def test_gemini_embedder_task_types_dim_and_l2_norm() -> None:
    fake_client = _FakeGenAIClient()
    embedder = GeminiEmbedder(client=fake_client)
    assert isinstance(embedder, EmbedderPort)

    doc_vecs = await embedder.embed_documents(["alpha doc", "beta doc"])
    assert len(doc_vecs) == 2
    for vec in doc_vecs:
        assert len(vec) == 768
        assert float(np.linalg.norm(vec)) == pytest.approx(1.0, abs=1e-5)

    doc_call = fake_client.models.calls[0]
    assert doc_call["model"] == "gemini-embedding-001"
    assert doc_call["config"].output_dimensionality == 768
    assert doc_call["config"].task_type == "RETRIEVAL_DOCUMENT"

    query_vec = await embedder.embed_query("what is alpha?")
    assert len(query_vec) == 768
    assert float(np.linalg.norm(query_vec)) == pytest.approx(1.0, abs=1e-5)

    query_call = fake_client.models.calls[1]
    assert query_call["model"] == "gemini-embedding-001"
    assert query_call["config"].output_dimensionality == 768
    assert query_call["config"].task_type == "RETRIEVAL_QUERY"
