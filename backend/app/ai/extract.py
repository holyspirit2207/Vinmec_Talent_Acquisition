"""Bounded content extraction facade without client metadata (AI-IN-01)."""

from __future__ import annotations

from dataclasses import dataclass

from app.ai.docx_parser import parse_docx
from app.ai.pdf_parser import parse_pdf
from app.ai.sniff import DocumentType, sniff_document


@dataclass(frozen=True, slots=True)
class ExtractedText:
    text: str
    document_type: DocumentType
    page_count: int | None
    hidden_text_removed: bool


def extract_text(document: bytes) -> ExtractedText:
    """Sniff content first, then delegate to the bounded matching parser."""
    document_type = sniff_document(document)
    if document_type is DocumentType.PDF:
        result = parse_pdf(document)
        return ExtractedText(result.text, document_type, result.page_count, False)
    result = parse_docx(document)
    return ExtractedText(result.text, document_type, None, result.hidden_text_removed)
