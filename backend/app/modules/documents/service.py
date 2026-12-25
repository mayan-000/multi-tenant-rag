from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.ports import StoragePort
from app.adapters.r2_adapter import R2StorageAdapter
from app.modules.documents.models import Document
from app.shared.outbox import (
    DOCUMENT_ACL_CHANGED,
    DOCUMENT_DELETED,
    DOCUMENT_UPDATED,
    DOCUMENT_UPLOADED,
    enqueue_outbox_event,
)
from app.shared.security import TenantContext

ALLOWED_EXTENSIONS = {".pdf", ".md", ".txt"}
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def get_storage_port() -> StoragePort:
    """FastAPI dependency returning the configured object storage adapter."""
    return R2StorageAdapter()


def _sanitize_filename(filename: str | None) -> str:
    raw_name = Path(filename or "document.txt").name
    cleaned = _SAFE_FILENAME_RE.sub("_", raw_name).strip("._")
    return cleaned or "document.txt"


def _validate_extension(filename: str | None) -> str:
    safe_name = _sanitize_filename(filename)
    ext = Path(safe_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file extension '{ext}'. Allowed: .pdf, .md, .txt",
        )
    return safe_name


def _normalize_acl_groups(acl_groups: list[str] | None) -> list[str]:
    if not acl_groups:
        return ["general"]
    cleaned = [g.strip() for g in acl_groups if g and g.strip()]
    return list(dict.fromkeys(cleaned)) or ["general"]


async def upload_document(
    db: AsyncSession,
    ctx: TenantContext,
    storage: StoragePort,
    file: UploadFile,
    title: str | None = None,
    acl_groups: list[str] | None = None,
) -> Document:
    safe_filename = _validate_extension(file.filename)
    data = await file.read()
    if not data:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty",
        )

    # Enforce tenant max_docs cap (active non-deleted documents)
    max_docs_row = (
        await db.execute(
            text("SELECT max_docs FROM tenants WHERE id = :tid"),
            {"tid": ctx.tenant_id},
        )
    ).first()
    if max_docs_row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Tenant not found",
        )
    max_docs = int(max_docs_row[0])

    active_count_result = await db.execute(
        select(func.count())
        .select_from(Document)
        .where(Document.tenant_id == ctx.tenant_id, Document.deleted_at.is_(None))
    )
    active_count = int(active_count_result.scalar_one())
    if active_count >= max_docs:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Tenant document limit reached ({max_docs})",
        )

    doc_id = uuid4()
    file_hash = hashlib.sha256(data).hexdigest()
    r2_key = f"{ctx.tenant_id}/{doc_id}/{safe_filename}"
    content_type = file.content_type or "application/octet-stream"
    doc_title = (title or "").strip() or Path(safe_filename).stem
    normalized_acl = _normalize_acl_groups(acl_groups)

    await storage.put_object(r2_key, data, content_type)

    doc = Document(
        id=doc_id,
        tenant_id=ctx.tenant_id,
        uploaded_by=ctx.user_id,
        title=doc_title,
        r2_key=r2_key,
        file_hash=file_hash,
        acl_groups=normalized_acl,
        status="QUEUED",
        chunk_count=0,
    )
    db.add(doc)
    await db.flush()

    await enqueue_outbox_event(
        db,
        ctx.tenant_id,
        DOCUMENT_UPLOADED,
        {
            "doc_id": str(doc_id),
            "r2_key": r2_key,
            "title": doc_title,
            "acl_groups": normalized_acl,
        },
    )
    await db.refresh(doc)
    return doc


async def update_document(
    db: AsyncSession,
    ctx: TenantContext,
    storage: StoragePort,
    doc_id: UUID,
    file: UploadFile,
    title: str | None = None,
) -> Document:
    doc = await get_document(db, ctx, doc_id)
    safe_filename = _validate_extension(file.filename)
    data = await file.read()
    if not data:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty",
        )

    file_hash = hashlib.sha256(data).hexdigest()
    r2_key = f"{ctx.tenant_id}/{doc.id}/{safe_filename}"
    content_type = file.content_type or "application/octet-stream"

    await storage.put_object(r2_key, data, content_type)

    doc.file_hash = file_hash
    doc.r2_key = r2_key
    if title is not None and title.strip():
        doc.title = title.strip()
    doc.status = "QUEUED"
    doc.error_message = None
    await db.flush()

    await enqueue_outbox_event(
        db,
        ctx.tenant_id,
        DOCUMENT_UPDATED,
        {
            "doc_id": str(doc.id),
            "r2_key": r2_key,
            "title": doc.title,
            "acl_groups": list(doc.acl_groups),
        },
    )
    await db.refresh(doc)
    return doc


async def list_documents(db: AsyncSession, ctx: TenantContext) -> list[Document]:
    result = await db.execute(
        select(Document)
        .where(Document.tenant_id == ctx.tenant_id, Document.deleted_at.is_(None))
        .order_by(Document.created_at.desc())
    )
    return list(result.scalars().all())


async def get_document(db: AsyncSession, ctx: TenantContext, doc_id: UUID) -> Document:
    result = await db.execute(
        select(Document).where(
            Document.id == doc_id,
            Document.tenant_id == ctx.tenant_id,
            Document.deleted_at.is_(None),
        )
    )
    doc = result.scalar_one_or_none()
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )
    return doc


async def update_document_acl(
    db: AsyncSession,
    ctx: TenantContext,
    doc_id: UUID,
    acl_groups: list[str],
) -> Document:
    doc = await get_document(db, ctx, doc_id)
    normalized_acl = _normalize_acl_groups(acl_groups)
    doc.acl_groups = normalized_acl
    await db.flush()

    await enqueue_outbox_event(
        db,
        ctx.tenant_id,
        DOCUMENT_ACL_CHANGED,
        {
            "doc_id": str(doc.id),
            "acl_groups": normalized_acl,
        },
    )
    await db.refresh(doc)
    return doc


async def soft_delete_document(
    db: AsyncSession,
    ctx: TenantContext,
    doc_id: UUID,
) -> Document:
    doc = await get_document(db, ctx, doc_id)
    doc.deleted_at = datetime.now(UTC)
    await db.flush()

    await enqueue_outbox_event(
        db,
        ctx.tenant_id,
        DOCUMENT_DELETED,
        {"doc_id": str(doc.id)},
    )
    await db.refresh(doc)
    return doc


async def set_document_ingestion_status(
    session: AsyncSession,
    doc_id: UUID,
    status_value: str,
    chunk_count: int | None = None,
    error_message: str | None = None,
) -> None:
    """Explicit interface for ingestion consumer to update document status."""
    result = await session.execute(select(Document).where(Document.id == doc_id))
    doc = result.scalar_one_or_none()
    if doc is None:
        return
    doc.status = status_value
    if chunk_count is not None:
        doc.chunk_count = chunk_count
    doc.error_message = error_message
    await session.flush()
