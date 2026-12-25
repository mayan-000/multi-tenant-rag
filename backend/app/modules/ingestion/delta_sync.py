from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ingestion.chunker import ChildChunkData, ParentChunkData


def format_halfvec(vec: Sequence[float]) -> str:
    """Format a float vector as a pgvector halfvec literal string."""
    return "[" + ",".join(f"{float(v):.6f}" for v in vec) + "]"


async def sync_document_chunks(
    session: AsyncSession,
    tenant_id: UUID,
    doc_id: UUID,
    acl_groups: list[str],
    parents: list[ParentChunkData],
    children: list[ChildChunkData],
    embeddings: list[list[float]],
    model_version: str = "gemini-embedding-001-768d-l2",
) -> int:
    """Upsert parent/child chunks and remove stale children and orphan parents.

    Must be executed inside a tenant-scoped transaction (`SET LOCAL app.current_tenant_id`).
    """
    if len(children) != len(embeddings):
        raise ValueError(
            f"Mismatch between children ({len(children)}) and embeddings ({len(embeddings)})"
        )

    for parent in parents:
        await session.execute(
            text(
                """
                INSERT INTO parent_chunks (
                    id, tenant_id, doc_id, section_title, page_number, content
                )
                VALUES (
                    :id, :tenant_id, :doc_id, :section_title, :page_number, :content
                )
                ON CONFLICT (id) DO UPDATE SET
                    section_title = EXCLUDED.section_title,
                    page_number = EXCLUDED.page_number,
                    content = EXCLUDED.content
                """
            ),
            {
                "id": parent.id,
                "tenant_id": tenant_id,
                "doc_id": doc_id,
                "section_title": parent.section_title,
                "page_number": parent.page_number,
                "content": parent.content,
            },
        )

    active_chunk_ids: list[str] = []
    for child, vec in zip(children, embeddings, strict=True):
        active_chunk_ids.append(child.chunk_id)
        await session.execute(
            text(
                """
                INSERT INTO child_chunks (
                    chunk_id,
                    tenant_id,
                    doc_id,
                    parent_id,
                    acl_groups,
                    is_deleted,
                    content,
                    embedding,
                    model_version
                )
                VALUES (
                    :chunk_id,
                    :tenant_id,
                    :doc_id,
                    :parent_id,
                    :acl_groups,
                    false,
                    :content,
                    CAST(:embedding AS halfvec(768)),
                    :model_version
                )
                ON CONFLICT (tenant_id, chunk_id) DO UPDATE SET
                    parent_id = EXCLUDED.parent_id,
                    acl_groups = EXCLUDED.acl_groups,
                    is_deleted = false,
                    content = EXCLUDED.content,
                    embedding = EXCLUDED.embedding,
                    model_version = EXCLUDED.model_version
                """
            ),
            {
                "chunk_id": child.chunk_id,
                "tenant_id": tenant_id,
                "doc_id": doc_id,
                "parent_id": child.parent_id,
                "acl_groups": acl_groups,
                "content": child.content,
                "embedding": format_halfvec(vec),
                "model_version": model_version,
            },
        )

    # Delta hygiene: remove stale child chunks no longer present in this document version.
    if active_chunk_ids:
        await session.execute(
            text(
                """
                DELETE FROM child_chunks
                WHERE tenant_id = :tenant_id
                  AND doc_id = :doc_id
                  AND NOT (chunk_id = ANY(:active_chunk_ids))
                """
            ),
            {
                "tenant_id": tenant_id,
                "doc_id": doc_id,
                "active_chunk_ids": active_chunk_ids,
            },
        )
    else:
        await session.execute(
            text(
                """
                DELETE FROM child_chunks
                WHERE tenant_id = :tenant_id
                  AND doc_id = :doc_id
                """
            ),
            {"tenant_id": tenant_id, "doc_id": doc_id},
        )

    # Delta hygiene: remove orphan parent chunks with no remaining child chunks.
    await session.execute(
        text(
            """
            DELETE FROM parent_chunks p
            WHERE p.tenant_id = :tenant_id
              AND p.doc_id = :doc_id
              AND NOT EXISTS (
                  SELECT 1
                  FROM child_chunks c
                  WHERE c.tenant_id = p.tenant_id
                    AND c.parent_id = p.id
              )
            """
        ),
        {"tenant_id": tenant_id, "doc_id": doc_id},
    )

    return len(active_chunk_ids)
