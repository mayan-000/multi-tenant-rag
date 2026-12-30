from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import pymupdf

_HEADING_RE = re.compile(r"^(#{1,3})\s+(.+?)\s*$")


@dataclass(frozen=True)
class ParsedSection:
    section_title: str
    page_number: int
    text: str


def _sanitize_text(raw: str) -> str:
    """Strip NUL bytes rejected by PostgreSQL UTF-8 TEXT columns."""
    return raw.replace("\x00", "").strip()


def _parse_pdf(data: bytes) -> list[ParsedSection]:
    sections: list[ParsedSection] = []
    doc = pymupdf.open(stream=data, filetype="pdf")
    try:
        for page_idx in range(len(doc)):
            page = doc[page_idx]
            page_text = _sanitize_text(str(page.get_text("text")))
            if not page_text:
                continue
            page_num = page_idx + 1
            sections.append(
                ParsedSection(
                    section_title=f"Page {page_num}",
                    page_number=page_num,
                    text=page_text,
                )
            )
    finally:
        doc.close()
    return sections


def _parse_text_or_markdown(data: bytes) -> list[ParsedSection]:
    decoded = _sanitize_text(data.decode("utf-8", errors="replace"))
    if not decoded:
        return []

    sections: list[ParsedSection] = []
    current_title = "Introduction"
    buffer: list[str] = []

    for line in decoded.splitlines():
        match = _HEADING_RE.match(line)
        if match:
            body = "\n".join(buffer).strip()
            if body:
                sections.append(
                    ParsedSection(
                        section_title=current_title,
                        page_number=1,
                        text=body,
                    )
                )
            current_title = match.group(2).strip()
            buffer = []
        else:
            buffer.append(line)

    tail = "\n".join(buffer).strip()
    if tail:
        sections.append(
            ParsedSection(
                section_title=current_title,
                page_number=1,
                text=tail,
            )
        )

    return sections


def parse_document_bytes(filename: str, data: bytes) -> list[ParsedSection]:
    """Parse PDF, Markdown, or plain text bytes into structured sections."""
    ext = Path(filename).suffix.lower()
    if ext == ".pdf":
        return _parse_pdf(data)
    if ext in {".md", ".txt"}:
        return _parse_text_or_markdown(data)
    raise ValueError(f"Unsupported file extension for parsing: '{ext}'")
