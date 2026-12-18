from __future__ import annotations

import io
import re
from dataclasses import dataclass
from pathlib import Path

MAX_ATTACHMENT_BYTES = 5 * 1024 * 1024
MAX_EXTRACTED_CHARS = 20_000

TEXT_EXTENSIONS = frozenset({".txt", ".text", ".md", ".markdown", ".csv", ".log", ".json"})
DOC_EXTENSIONS = frozenset({".pdf", ".docx"})
ALLOWED_EXTENSIONS = TEXT_EXTENSIONS | DOC_EXTENSIONS


class AttachmentError(ValueError):
    """Validation problem that should be shown to the user."""


@dataclass(frozen=True)
class ExtractedAttachment:
    filename: str
    text: str
    char_count: int
    truncated: bool
    kind: str


def _clean_text(raw: str) -> str:
    cleaned = raw.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    cleaned = re.sub(r"[ \t]+\n", "\n", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def _extract_text_file(data: bytes) -> str:
    return _clean_text(data.decode("utf-8", errors="replace"))


def _extract_pdf(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    pages = [page.extract_text() or "" for page in reader.pages]
    return _clean_text("\n\n".join(pages))


def _extract_docx(data: bytes) -> str:
    from docx import Document

    document = Document(io.BytesIO(data))
    parts = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.append(" | ".join(cell.text for cell in row.cells))
    return _clean_text("\n".join(parts))


def extract_text(filename: str, data: bytes) -> ExtractedAttachment:
    """Extract plain text from an uploaded file so it can become a note."""
    name = Path(filename).name
    extension = Path(name).suffix.lower()

    if extension not in ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
        raise AttachmentError(f"Unsupported file type. Use: {allowed}")
    if not data:
        raise AttachmentError("That file is empty.")
    if len(data) > MAX_ATTACHMENT_BYTES:
        raise AttachmentError("That file is too large. Maximum size is 5 MB.")

    if extension in TEXT_EXTENSIONS:
        text = _extract_text_file(data)
        kind = "text"
    elif extension == ".pdf":
        text = _extract_pdf(data)
        kind = "pdf"
    else:
        text = _extract_docx(data)
        kind = "docx"

    if not text:
        raise AttachmentError("No readable text was found in that file.")

    truncated = len(text) > MAX_EXTRACTED_CHARS
    if truncated:
        text = text[:MAX_EXTRACTED_CHARS].rstrip() + "\n\n[Content truncated to 20,000 characters]"

    return ExtractedAttachment(
        filename=name,
        text=text,
        char_count=len(text),
        truncated=truncated,
        kind=kind,
    )
