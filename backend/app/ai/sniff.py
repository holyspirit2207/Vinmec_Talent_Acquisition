"""Content-only document type detection (AI-IN-01)."""

from __future__ import annotations

from enum import Enum
from io import BytesIO
import zipfile


class DocumentType(str, Enum):
    PDF = "pdf"
    DOCX = "docx"


class SniffCode(str, Enum):
    UNKNOWN_TYPE = "document_unknown_type"


class SniffError(Exception):
    def __init__(self, code: SniffCode = SniffCode.UNKNOWN_TYPE) -> None:
        self.code = code
        super().__init__(code.value)


def sniff_document(document: bytes) -> DocumentType:
    """Determine type from magic bytes and ZIP members, never metadata."""
    if not isinstance(document, bytes):
        raise SniffError()
    if document.startswith(b"%PDF-"):
        return DocumentType.PDF
    if document.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
        try:
            with zipfile.ZipFile(BytesIO(document)) as archive:
                names = {info.filename for info in archive.infolist()}
        except (OSError, ValueError, zipfile.BadZipFile):
            raise SniffError() from None
        if "[Content_Types].xml" in names and "word/document.xml" in names:
            return DocumentType.DOCX
    raise SniffError()
