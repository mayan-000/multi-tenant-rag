from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.retrieval.schemas import RetrievedChunk


def _format_halfvec(vec: Sequence[float]) -> str:
    """Format a float vector as a pgvector halfvec literal string."""
    return "[" + ",".join(f"{float(v):.6f}" for v in vec) + "]"


async def _configure_hnsw_iterative_scan(session: AsyncSession) -> None:
    """Enable pgvector >= 0.8.2 iterative HNSW scanning for filtered vector queries."""
    await session.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order;"))
    await session.execute(text("SET LOCAL hnsw.ef_search = 64;"))


async def hybrid_search(
    session: AsyncSession,
    query_text: str,
    query_embedding: Sequence[float],
    user_acl_groups: Sequence[str],
    dense_limit: int = 25,
    sparse_limit: int = 25,
    rrf_limit: int = 20,
    rrf_k: int = 60,
) -> tuple[list[RetrievedChunk], int, int]:
    """Run filtered dense (halfvec) + sparse (tsvector) search merged via RRF.

    Must run inside a tenant-scoped transaction (`SET LOCAL app.current_tenant_id`).
    """
    acl_list = list(user_acl_groups)
    if not acl_list:
        return [], 0, 0

    await _configure_hnsw_iterative_scan(session)

    sql = text(
        """
        WITH dense AS (
            SELECT
                chunk_id,
                parent_id,
                doc_id,
                content,
                ROW_NUMBER() OVER (
                    ORDER BY embedding <=> CAST(:qvec AS halfvec(768))
                ) AS rank
            FROM child_chunks
            WHERE is_deleted = false
              AND acl_groups && CAST(:user_acl_groups AS text[])
            ORDER BY embedding <=> CAST(:qvec AS halfvec(768))
            LIMIT :dense_limit
        ),
        sparse AS (
            SELECT
                chunk_id,
                parent_id,
                doc_id,
                content,
                ROW_NUMBER() OVER (
                    ORDER BY ts_rank_cd(search_tsv, plainto_tsquery('english', :query)) DESC
                ) AS rank
            FROM child_chunks
            WHERE is_deleted = false
              AND acl_groups && CAST(:user_acl_groups AS text[])
              AND search_tsv @@ plainto_tsquery('english', :query)
            ORDER BY ts_rank_cd(search_tsv, plainto_tsquery('english', :query)) DESC
            LIMIT :sparse_limit
        ),
        rrf AS (
            SELECT
                COALESCE(d.chunk_id, s.chunk_id) AS chunk_id,
                COALESCE(d.parent_id, s.parent_id) AS parent_id,
                COALESCE(d.doc_id, s.doc_id) AS doc_id,
                COALESCE(d.content, s.content) AS content,
                d.rank AS dense_rank,
                s.rank AS sparse_rank,
                COALESCE(1.0 / (:rrf_k + d.rank), 0.0)
                    + COALESCE(1.0 / (:rrf_k + s.rank), 0.0) AS rrf_score
            FROM dense d
            FULL OUTER JOIN sparse s ON d.chunk_id = s.chunk_id
            ORDER BY rrf_score DESC, COALESCE(d.rank, 999999) ASC
            LIMIT :rrf_limit
        )
        SELECT
            r.chunk_id,
            r.parent_id,
            r.doc_id,
            p.section_title,
            p.page_number,
            r.content,
            r.dense_rank,
            r.sparse_rank,
            r.rrf_score,
            (SELECT COUNT(*) FROM dense) AS dense_count,
            (SELECT COUNT(*) FROM sparse) AS sparse_count
        FROM rrf r
        LEFT JOIN parent_chunks p ON p.id = r.parent_id
        ORDER BY r.rrf_score DESC, COALESCE(r.dense_rank, 999999) ASC
        """
    )

    result = await session.execute(
        sql,
        {
            "qvec": _format_halfvec(query_embedding),
            "query": query_text,
            "user_acl_groups": acl_list,
            "dense_limit": dense_limit,
            "sparse_limit": sparse_limit,
            "rrf_limit": rrf_limit,
            "rrf_k": rrf_k,
        },
    )
    rows = result.mappings().all()
    if not rows:
        return [], 0, 0

    dense_count = int(rows[0]["dense_count"])
    sparse_count = int(rows[0]["sparse_count"])
    chunks = [
        RetrievedChunk(
            chunk_id=str(row["chunk_id"]),
            parent_id=row["parent_id"],
            doc_id=row["doc_id"],
            section_title=row["section_title"],
            page_number=row["page_number"],
            content=str(row["content"]),
            dense_rank=int(row["dense_rank"]) if row["dense_rank"] is not None else None,
            sparse_rank=int(row["sparse_rank"]) if row["sparse_rank"] is not None else None,
            rrf_score=float(row["rrf_score"]),
        )
        for row in rows
    ]
    return chunks, dense_count, sparse_count


async def vector_only_search(
    session: AsyncSession,
    query_embedding: Sequence[float],
    user_acl_groups: Sequence[str],
    limit: int = 20,
) -> list[RetrievedChunk]:
    """Run filtered dense-only (halfvec) search with iterative HNSW scan."""
    acl_list = list(user_acl_groups)
    if not acl_list:
        return []

    await _configure_hnsw_iterative_scan(session)

    sql = text(
        """
        SELECT
            c.chunk_id,
            c.parent_id,
            c.doc_id,
            p.section_title,
            p.page_number,
            c.content,
            ROW_NUMBER() OVER (
                ORDER BY c.embedding <=> CAST(:qvec AS halfvec(768))
            ) AS dense_rank,
            1.0 - (c.embedding <=> CAST(:qvec AS halfvec(768))) AS similarity
        FROM child_chunks c
        LEFT JOIN parent_chunks p ON p.id = c.parent_id
        WHERE c.is_deleted = false
          AND c.acl_groups && CAST(:user_acl_groups AS text[])
        ORDER BY c.embedding <=> CAST(:qvec AS halfvec(768))
        LIMIT :limit
        """
    )
    result = await session.execute(
        sql,
        {
            "qvec": _format_halfvec(query_embedding),
            "user_acl_groups": acl_list,
            "limit": limit,
        },
    )
    return [
        RetrievedChunk(
            chunk_id=str(row["chunk_id"]),
            parent_id=row["parent_id"],
            doc_id=row["doc_id"],
            section_title=row["section_title"],
            page_number=row["page_number"],
            content=str(row["content"]),
            dense_rank=int(row["dense_rank"]),
            rrf_score=float(row["similarity"]),
        )
        for row in result.mappings().all()
    ]


async def keyword_only_search(
    session: AsyncSession,
    query_text: str,
    user_acl_groups: Sequence[str],
    limit: int = 20,
) -> list[RetrievedChunk]:
    """Run filtered sparse-only (tsvector) lexical search."""
    acl_list = list(user_acl_groups)
    if not acl_list:
        return []

    sql = text(
        """
        SELECT
            c.chunk_id,
            c.parent_id,
            c.doc_id,
            p.section_title,
            p.page_number,
            c.content,
            ROW_NUMBER() OVER (
                ORDER BY ts_rank_cd(c.search_tsv, plainto_tsquery('english', :query)) DESC
            ) AS sparse_rank,
            ts_rank_cd(c.search_tsv, plainto_tsquery('english', :query)) AS rank_score
        FROM child_chunks c
        LEFT JOIN parent_chunks p ON p.id = c.parent_id
        WHERE c.is_deleted = false
          AND c.acl_groups && CAST(:user_acl_groups AS text[])
          AND c.search_tsv @@ plainto_tsquery('english', :query)
        ORDER BY rank_score DESC
        LIMIT :limit
        """
    )
    result = await session.execute(
        sql,
        {
            "query": query_text,
            "user_acl_groups": acl_list,
            "limit": limit,
        },
    )
    return [
        RetrievedChunk(
            chunk_id=str(row["chunk_id"]),
            parent_id=row["parent_id"],
            doc_id=row["doc_id"],
            section_title=row["section_title"],
            page_number=row["page_number"],
            content=str(row["content"]),
            sparse_rank=int(row["sparse_rank"]),
            rrf_score=float(row["rank_score"]),
        )
        for row in result.mappings().all()
    ]


async def fetch_parent_sections(
    session: AsyncSession,
    parent_ids: Sequence[UUID],
) -> dict[UUID, tuple[str | None, int | None, str]]:
    """Fetch full parent section content for parent-child context expansion."""
    unique_ids = list(dict.fromkeys(parent_ids))
    if not unique_ids:
        return {}

    sql = text(
        """
        SELECT id, section_title, page_number, content
        FROM parent_chunks
        WHERE id = ANY(CAST(:parent_ids AS uuid[]))
        """
    )
    result = await session.execute(sql, {"parent_ids": unique_ids})
    return {
        row["id"]: (row["section_title"], row["page_number"], str(row["content"]))
        for row in result.mappings().all()
    }
