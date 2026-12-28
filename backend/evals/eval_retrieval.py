from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import re
import sys
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import text

# Ensure `backend/` is importable when executed as `python evals/eval_retrieval.py`
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.adapters.cohere_adapter import CohereReranker  # noqa: E402
from app.adapters.gemini_adapter import GeminiEmbedder  # noqa: E402
from app.adapters.ports import EmbedderPort, RerankerPort, RerankItem, RerankResult  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.modules.retrieval.hybrid_search import (  # noqa: E402
    hybrid_search,
    keyword_only_search,
    vector_only_search,
)
from app.shared.database import AppSessionLocal, app_engine, tenant_session  # noqa: E402

_TOKEN_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def _tokenize(text_value: str) -> list[str]:
    return _TOKEN_RE.findall(text_value.lower())


class LocalHashEmbedder:
    """Deterministic 768d unit-norm feature-hash embedder for offline evals (no ML weights)."""

    def __init__(self, dim: int = 768) -> None:
        self._dim = dim

    def _encode(self, text_value: str) -> list[float]:
        vec = [0.0] * self._dim
        tokens = _tokenize(text_value)
        if not tokens:
            vec[0] = 1.0
            return vec

        # Combine unigrams and character 3-grams for semantic-like overlap
        features: list[str] = list(tokens)
        for tok in tokens:
            if len(tok) >= 4:
                for i in range(len(tok) - 2):
                    features.append(f"c:{tok[i:i + 3]}")

        for feat in features:
            digest = hashlib.sha256(feat.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:4], "big") % self._dim
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            weight = 1.5 if not feat.startswith("c:") else 0.5
            vec[idx] += sign * weight

        norm = math.sqrt(sum(v * v for v in vec))
        if norm == 0.0:
            vec[0] = 1.0
            return vec
        return [v / norm for v in vec]

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._encode(t) for t in texts]

    async def embed_query(self, text: str) -> list[float]:
        return self._encode(text)


class LocalLexicalReranker:
    """Deterministic lexical + exact-phrase reranker for offline evals."""

    async def rerank(
        self,
        query: str,
        documents: list[str],
        top_n: int,
    ) -> RerankResult:
        q_tokens = set(_tokenize(query))
        q_lower = query.lower()
        scored: list[tuple[int, float]] = []

        for idx, doc in enumerate(documents):
            d_tokens = set(_tokenize(doc))
            overlap = len(q_tokens & d_tokens)
            # Boost exact hyphenated codes/identifiers (e.g., ERR-4092, BTG-ER-7)
            code_bonus = sum(
                2.5
                for tok in q_tokens
                if "-" in tok and tok in doc.lower()
            )
            phrase_bonus = 1.5 if q_lower in doc.lower() else 0.0
            rrf_prior = 1.0 / (idx + 5)
            score = overlap + code_bonus + phrase_bonus + rrf_prior
            scored.append((idx, round(score, 6)))

        scored.sort(key=lambda item: item[1], reverse=True)
        items = [
            RerankItem(index=idx, score=score)
            for idx, score in scored[: min(top_n, len(documents))]
        ]
        return RerankResult(items=items, rerank_status="cohere")


def _format_halfvec(vec: list[float]) -> str:
    return "[" + ",".join(f"{float(v):.6f}" for v in vec) + "]"


async def _ingest_eval_corpus(
    tenant_id: UUID,
    corpus: list[dict[str, object]],
    embedder: EmbedderPort,
) -> dict[str, str]:
    """Insert synthetic golden corpus into temporary eval tenant; return chunk_id -> chunk_key."""
    texts = [str(item["content"]) for item in corpus]
    embeddings = await embedder.embed_documents(texts)
    chunk_id_to_key: dict[str, str] = {}

    async with tenant_session(tenant_id) as session:
        doc_id = uuid4()
        await session.execute(
            text(
                """
                INSERT INTO documents (
                    id, tenant_id, title, r2_key, file_hash, acl_groups, status, chunk_count
                )
                VALUES (
                    :id, :tenant_id, :title, :r2_key, :file_hash,
                    ARRAY['general']::text[], 'READY', :chunk_count
                )
                """
            ),
            {
                "id": doc_id,
                "tenant_id": tenant_id,
                "title": "Golden Evaluation Corpus",
                "r2_key": f"tenants/{tenant_id}/eval/golden.json",
                "file_hash": hashlib.sha256(b"golden-eval").hexdigest(),
                "chunk_count": len(corpus),
            },
        )

        for item, vec in zip(corpus, embeddings, strict=True):
            chunk_key = str(item["chunk_key"])
            parent_id = uuid4()
            chunk_id = f"eval_{chunk_key}"
            chunk_id_to_key[chunk_id] = chunk_key
            acl_groups = [str(g) for g in item.get("acl_groups", ["general"])]  # type: ignore[union-attr]

            await session.execute(
                text(
                    """
                    INSERT INTO parent_chunks (
                        id, tenant_id, doc_id, section_title, page_number, content
                    )
                    VALUES (
                        :id, :tenant_id, :doc_id, :section_title, :page_number, :content
                    )
                    """
                ),
                {
                    "id": parent_id,
                    "tenant_id": tenant_id,
                    "doc_id": doc_id,
                    "section_title": str(item["section_title"]),
                    "page_number": int(item["page_number"]),  # type: ignore[arg-type]
                    "content": str(item["content"]),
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
                        :acl_groups, false, :content,
                        CAST(:embedding AS halfvec(768)), 'eval-768d'
                    )
                    """
                ),
                {
                    "chunk_id": chunk_id,
                    "tenant_id": tenant_id,
                    "doc_id": doc_id,
                    "parent_id": parent_id,
                    "acl_groups": acl_groups,
                    "content": str(item["content"]),
                    "embedding": _format_halfvec(vec),
                },
            )

    return chunk_id_to_key


def _compute_metrics(
    ranked_keys: list[str],
    expected_keys: set[str],
    k: int = 5,
) -> tuple[float, float]:
    """Compute Recall@k (hit in top-k) and Reciprocal Rank (MRR component)."""
    top_k = ranked_keys[:k]
    recall_hit = 1.0 if any(key in expected_keys for key in top_k) else 0.0
    rr = 0.0
    for rank, key in enumerate(ranked_keys, start=1):
        if key in expected_keys:
            rr = 1.0 / rank
            break
    return recall_hit, rr


async def run_eval(use_live: bool = False) -> None:
    dataset_path = Path(__file__).resolve().parent / "golden_dataset.json"
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    corpus: list[dict[str, object]] = dataset["corpus"]
    questions: list[dict[str, object]] = dataset["questions"]

    settings = get_settings()
    embedder: EmbedderPort
    reranker: RerankerPort
    if use_live and settings.gemini_api_key:
        embedder = GeminiEmbedder(settings)
        mode_label = "live-gemini"
    else:
        embedder = LocalHashEmbedder(dim=768)
        mode_label = "local-deterministic"

    if use_live and settings.cohere_api_key:
        reranker = CohereReranker(settings)
    else:
        reranker = LocalLexicalReranker()

    # Create temporary isolated eval tenant
    suffix = uuid4().hex[:8]
    tenant_id: UUID
    async with AppSessionLocal() as session:
        res = await session.execute(
            text(
                """
                INSERT INTO tenants (name, slug, max_docs)
                VALUES (:name, :slug, 50)
                RETURNING id
                """
            ),
            {"name": f"Eval Tenant {suffix}", "slug": f"eval-{suffix}"},
        )
        tenant_id = res.scalar_one()
        await session.commit()

    try:
        chunk_id_to_key = await _ingest_eval_corpus(tenant_id, corpus, embedder)
        acl_groups = ["general", "finance", "engineering", "compliance", "security", "clinical"]

        modes = [
            "Vector Only (halfvec)",
            "Keyword Only (tsvector)",
            "Hybrid RRF (halfvec + tsvector)",
            "Hybrid RRF + Rerank",
        ]
        totals: dict[str, list[tuple[float, float]]] = {m: [] for m in modes}

        async with tenant_session(tenant_id) as session:
            for item in questions:
                query = str(item["query"])
                expected = {str(k) for k in item["expected_chunk_keys"]}  # type: ignore[union-attr]
                q_emb = await embedder.embed_query(query)

                # 1. Vector Only
                vec_chunks = await vector_only_search(session, q_emb, acl_groups, limit=10)
                vec_keys = [chunk_id_to_key[c.chunk_id] for c in vec_chunks]
                totals[modes[0]].append(_compute_metrics(vec_keys, expected, k=5))

                # 2. Keyword Only
                kw_chunks = await keyword_only_search(session, query, acl_groups, limit=10)
                kw_keys = [chunk_id_to_key[c.chunk_id] for c in kw_chunks]
                totals[modes[1]].append(_compute_metrics(kw_keys, expected, k=5))

                # 3. Hybrid RRF
                rrf_chunks, _, _ = await hybrid_search(
                    session, query, q_emb, acl_groups, rrf_limit=10
                )
                rrf_keys = [chunk_id_to_key[c.chunk_id] for c in rrf_chunks]
                totals[modes[2]].append(_compute_metrics(rrf_keys, expected, k=5))

                # 4. Hybrid RRF + Rerank
                rerank_res = await reranker.rerank(
                    query, [c.content for c in rrf_chunks], top_n=5
                )
                reranked_keys = [
                    chunk_id_to_key[rrf_chunks[r.index].chunk_id]
                    for r in rerank_res.items
                    if 0 <= r.index < len(rrf_chunks)
                ]
                totals[modes[3]].append(_compute_metrics(reranked_keys, expected, k=5))

        print(f"\n### Retrieval Evaluation ({len(questions)} Golden Queries | mode={mode_label})\n")
        print("| Retrieval Mode | Recall@5 | MRR |")
        print("| --- | ---: | ---: |")
        for mode in modes:
            scores = totals[mode]
            avg_recall = sum(r for r, _ in scores) / len(scores)
            avg_mrr = sum(m for _, m in scores) / len(scores)
            print(f"| {mode} | {avg_recall:.4f} | {avg_mrr:.4f} |")
        print()
    finally:
        async with tenant_session(tenant_id) as scoped:
            await scoped.execute(
                text("DELETE FROM documents WHERE tenant_id = :tid"),
                {"tid": tenant_id},
            )
        async with AppSessionLocal() as session:
            await session.execute(
                text("DELETE FROM tenants WHERE id = :tid"),
                {"tid": tenant_id},
            )
            await session.commit()
        await app_engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate retrieval modes against golden dataset.")
    parser.add_argument(
        "--live",
        action="store_true",
        help="Use live Gemini/Cohere APIs when API keys are configured.",
    )
    args = parser.parse_args()
    asyncio.run(run_eval(use_live=args.live))


if __name__ == "__main__":
    main()
