from __future__ import annotations

import asyncio
from pathlib import Path
from uuid import UUID

from sqlalchemy import text

from app.adapters.ports import CachePort, EmbedderPort, StoragePort
from app.modules.documents.service import set_document_ingestion_status
from app.modules.ingestion.chunker import chunk_sections
from app.modules.ingestion.delta_sync import sync_document_chunks
from app.modules.ingestion.parser import parse_document_bytes
from app.shared.database import worker_tenant_session
from app.shared.outbox import (
    DOCUMENT_ACL_CHANGED,
    DOCUMENT_DELETED,
    DOCUMENT_UPDATED,
    DOCUMENT_UPLOADED,
    OutboxEvent,
)


class IngestionConsumer:
    """Outbox event consumer for document ingestion, delta sync, ACL, and deletion."""

    def __init__(
        self,
        storage: StoragePort,
        embedder: EmbedderPort,
        cache: CachePort | None = None,
        model_version: str = "gemini-embedding-001-768d-l2",
    ) -> None:
        self._storage = storage
        self._embedder = embedder
        self._cache = cache
        self._model_version = model_version

    async def handle_event(self, event: OutboxEvent) -> None:
        if event.event_type in (DOCUMENT_UPLOADED, DOCUMENT_UPDATED):
            await self._handle_ingest(event)
        elif event.event_type == DOCUMENT_ACL_CHANGED:
            await self._handle_acl_changed(event)
        elif event.event_type == DOCUMENT_DELETED:
            await self._handle_deleted(event)
        else:
            raise ValueError(f"Unsupported outbox event type: {event.event_type}")

    async def _bump_cache_epoch(self, tenant_id: UUID) -> None:
        if self._cache is not None:
            await self._cache.bump_epoch(tenant_id)

    async def _handle_ingest(self, event: OutboxEvent) -> None:
        doc_id = UUID(str(event.payload["doc_id"]))
        r2_key = str(event.payload["r2_key"])
        title = str(event.payload.get("title") or Path(r2_key).stem)
        acl_groups = [str(g) for g in event.payload.get("acl_groups", ["general"])]

        async with worker_tenant_session(event.tenant_id) as session:
            await set_document_ingestion_status(session, doc_id, "PROCESSING")

        try:
            raw_bytes = await self._storage.get_object(r2_key)
            filename = Path(r2_key).name
            sections = await asyncio.to_thread(parse_document_bytes, filename, raw_bytes)
            parents, children = chunk_sections(
                tenant_id=event.tenant_id,
                doc_id=doc_id,
                doc_title=title,
                sections=sections,
            )
            embeddings = (
                await self._embedder.embed_documents([c.content for c in children])
                if children
                else []
            )

            async with worker_tenant_session(event.tenant_id) as session:
                chunk_count = await sync_document_chunks(
                    session=session,
                    tenant_id=event.tenant_id,
                    doc_id=doc_id,
                    acl_groups=acl_groups,
                    parents=parents,
                    children=children,
                    embeddings=embeddings,
                    model_version=self._model_version,
                )
                await set_document_ingestion_status(
                    session,
                    doc_id,
                    "READY",
                    chunk_count=chunk_count,
                    error_message=None,
                )

            await self._bump_cache_epoch(event.tenant_id)
        except Exception as exc:
            async with worker_tenant_session(event.tenant_id) as session:
                await set_document_ingestion_status(
                    session,
                    doc_id,
                    "FAILED",
                    error_message=str(exc)[:2000],
                )
            raise

    async def _handle_acl_changed(self, event: OutboxEvent) -> None:
        doc_id = UUID(str(event.payload["doc_id"]))
        acl_groups = [str(g) for g in event.payload.get("acl_groups", ["general"])]

        async with worker_tenant_session(event.tenant_id) as session:
            await session.execute(
                text(
                    """
                    UPDATE child_chunks
                    SET acl_groups = :acl_groups
                    WHERE tenant_id = :tenant_id
                      AND doc_id = :doc_id
                    """
                ),
                {
                    "acl_groups": acl_groups,
                    "tenant_id": event.tenant_id,
                    "doc_id": doc_id,
                },
            )

        await self._bump_cache_epoch(event.tenant_id)

    async def _handle_deleted(self, event: OutboxEvent) -> None:
        doc_id = UUID(str(event.payload["doc_id"]))

        async with worker_tenant_session(event.tenant_id) as session:
            await session.execute(
                text(
                    """
                    UPDATE child_chunks
                    SET is_deleted = true
                    WHERE tenant_id = :tenant_id
                      AND doc_id = :doc_id
                    """
                ),
                {
                    "tenant_id": event.tenant_id,
                    "doc_id": doc_id,
                },
            )

        await self._bump_cache_epoch(event.tenant_id)
