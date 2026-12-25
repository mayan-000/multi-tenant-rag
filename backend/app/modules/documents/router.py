from __future__ import annotations

import json
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.ports import StoragePort
from app.modules.documents.schemas import (
    DocumentAclUpdateRequest,
    DocumentListResponse,
    DocumentResponse,
)
from app.modules.documents.service import (
    get_document,
    get_storage_port,
    list_documents,
    soft_delete_document,
    update_document,
    update_document_acl,
    upload_document,
)
from app.shared.database import get_tenant_db
from app.shared.security import TenantContext, get_current_tenant_context, require_roles

router = APIRouter(prefix="/api/v1/documents", tags=["documents"])


def _parse_acl_form(raw: list[str] | None) -> list[str] | None:
    if raw is None:
        return None
    groups: list[str] = []
    for item in raw:
        stripped = item.strip()
        if not stripped:
            continue
        if stripped.startswith("["):
            try:
                parsed = json.loads(stripped)
                if isinstance(parsed, list):
                    groups.extend(str(x).strip() for x in parsed if str(x).strip())
                    continue
            except json.JSONDecodeError:
                pass
        groups.extend(part.strip() for part in stripped.split(",") if part.strip())
    return groups or None


@router.post("", response_model=DocumentResponse, status_code=status.HTTP_201_CREATED)
async def create_document(
    ctx: Annotated[TenantContext, Depends(require_roles("admin", "editor"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    storage: Annotated[StoragePort, Depends(get_storage_port)],
    file: Annotated[UploadFile, File(...)],
    title: Annotated[str | None, Form()] = None,
    acl_groups: Annotated[list[str] | None, Form()] = None,
) -> DocumentResponse:
    doc = await upload_document(
        db=db,
        ctx=ctx,
        storage=storage,
        file=file,
        title=title,
        acl_groups=_parse_acl_form(acl_groups),
    )
    return DocumentResponse.model_validate(doc)


@router.get("", response_model=DocumentListResponse)
async def get_documents(
    ctx: Annotated[TenantContext, Depends(get_current_tenant_context)],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> DocumentListResponse:
    docs = await list_documents(db=db, ctx=ctx)
    return DocumentListResponse(
        documents=[DocumentResponse.model_validate(d) for d in docs],
        total=len(docs),
    )


@router.get("/{doc_id}", response_model=DocumentResponse)
async def get_document_by_id(
    doc_id: UUID,
    ctx: Annotated[TenantContext, Depends(get_current_tenant_context)],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> DocumentResponse:
    doc = await get_document(db=db, ctx=ctx, doc_id=doc_id)
    return DocumentResponse.model_validate(doc)


@router.put("/{doc_id}", response_model=DocumentResponse)
async def replace_document(
    doc_id: UUID,
    ctx: Annotated[TenantContext, Depends(require_roles("admin", "editor"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    storage: Annotated[StoragePort, Depends(get_storage_port)],
    file: Annotated[UploadFile, File(...)],
    title: Annotated[str | None, Form()] = None,
) -> DocumentResponse:
    doc = await update_document(
        db=db,
        ctx=ctx,
        storage=storage,
        doc_id=doc_id,
        file=file,
        title=title,
    )
    return DocumentResponse.model_validate(doc)


@router.patch("/{doc_id}/acl", response_model=DocumentResponse)
async def patch_document_acl(
    doc_id: UUID,
    req: DocumentAclUpdateRequest,
    ctx: Annotated[TenantContext, Depends(require_roles("admin", "editor"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> DocumentResponse:
    doc = await update_document_acl(
        db=db,
        ctx=ctx,
        doc_id=doc_id,
        acl_groups=req.acl_groups,
    )
    return DocumentResponse.model_validate(doc)


@router.delete("/{doc_id}", response_model=DocumentResponse)
async def delete_document(
    doc_id: UUID,
    ctx: Annotated[TenantContext, Depends(require_roles("admin", "editor"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> DocumentResponse:
    doc = await soft_delete_document(db=db, ctx=ctx, doc_id=doc_id)
    return DocumentResponse.model_validate(doc)
