from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class DocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    uploaded_by: UUID | None
    title: str
    r2_key: str
    file_hash: str
    acl_groups: list[str]
    status: str
    chunk_count: int
    error_message: str | None
    deleted_at: datetime | None
    created_at: datetime


class DocumentListResponse(BaseModel):
    documents: list[DocumentResponse]
    total: int


class DocumentAclUpdateRequest(BaseModel):
    acl_groups: list[str] = Field(min_length=1)
