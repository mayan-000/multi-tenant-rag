from __future__ import annotations

import hashlib
from dataclasses import dataclass
from uuid import NAMESPACE_URL, UUID, uuid5

from app.modules.ingestion.parser import ParsedSection

DEFAULT_PARENT_MAX_CHARS = 4800  # ~1,200 tokens
DEFAULT_CHILD_MAX_CHARS = 1000  # ~250 tokens
DEFAULT_CHILD_OVERLAP_CHARS = 100


@dataclass(frozen=True)
class ParentChunkData:
    id: UUID
    section_title: str
    page_number: int
    content: str


@dataclass(frozen=True)
class ChildChunkData:
    chunk_id: str
    parent_id: UUID
    content: str


def _split_text(text: str, max_chars: int, overlap_chars: int = 0) -> list[str]:
    cleaned = text.strip()
    if not cleaned:
        return []
    if len(cleaned) <= max_chars:
        return [cleaned]

    step = max(1, max_chars - overlap_chars)
    pieces: list[str] = []
    start = 0
    length = len(cleaned)

    while start < length:
        end = min(length, start + max_chars)
        if end < length:
            # Prefer splitting on a paragraph or whitespace boundary if available.
            split_at = cleaned.rfind("\n\n", start + step // 2, end)
            if split_at == -1:
                split_at = cleaned.rfind(" ", start + step // 2, end)
            if split_at != -1 and split_at > start:
                end = split_at
        piece = cleaned[start:end].strip()
        if piece:
            pieces.append(piece)
        if end >= length:
            break
        start = max(start + 1, end - overlap_chars)

    return pieces


def chunk_sections(
    tenant_id: UUID,
    doc_id: UUID,
    doc_title: str,
    sections: list[ParsedSection],
    parent_max_chars: int = DEFAULT_PARENT_MAX_CHARS,
    child_max_chars: int = DEFAULT_CHILD_MAX_CHARS,
    child_overlap_chars: int = DEFAULT_CHILD_OVERLAP_CHARS,
) -> tuple[list[ParentChunkData], list[ChildChunkData]]:
    """Build deterministic parent and contextual child chunks from parsed sections."""
    parents: list[ParentChunkData] = []
    children: list[ChildChunkData] = []
    parent_idx = 0
    child_idx = 0

    for section in sections:
        header = f"[{doc_title} | {section.section_title} | Page {section.page_number}]"
        parent_pieces = _split_text(section.text, max_chars=parent_max_chars, overlap_chars=0)
        for parent_body in parent_pieces:
            parent_content = f"{header}\n{parent_body}"
            parent_hash = hashlib.sha256(parent_content.encode("utf-8")).hexdigest()
            parent_id = uuid5(
                NAMESPACE_URL,
                f"{tenant_id}:{doc_id}:{parent_idx}:{parent_hash}",
            )
            parents.append(
                ParentChunkData(
                    id=parent_id,
                    section_title=section.section_title,
                    page_number=section.page_number,
                    content=parent_content,
                )
            )
            parent_idx += 1

            child_pieces = _split_text(
                parent_body,
                max_chars=child_max_chars,
                overlap_chars=child_overlap_chars,
            )
            for child_body in child_pieces:
                child_content = f"{header}\n{child_body}"
                content_hash = hashlib.sha256(child_content.encode("utf-8")).hexdigest()
                chunk_id = hashlib.sha256(
                    f"{tenant_id}:{doc_id}:{child_idx}:{content_hash}".encode()
                ).hexdigest()
                children.append(
                    ChildChunkData(
                        chunk_id=chunk_id,
                        parent_id=parent_id,
                        content=child_content,
                    )
                )
                child_idx += 1

    return parents, children
