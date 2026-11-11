"""Bounded stdlib DOCX extraction (AI-IN-03, AI-IN-04)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from io import BytesIO
import zipfile
from xml.etree import ElementTree


MAX_INPUT_BYTES = 10 * 1024 * 1024
MAX_ZIP_ENTRIES = 256
MAX_EXPANDED_BYTES = 20 * 1024 * 1024
MAX_COMPRESSION_RATIO = 100
MAX_CHARACTERS = 100_000
MIN_VISIBLE_HALF_POINTS = 4

_WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_PACKAGE_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_FORBIDDEN_XML = (b"<!DOCTYPE", b"<!ENTITY")


class DocxParseCode(str, Enum):
    INPUT_TOO_LARGE = "docx_input_too_large"
    ARCHIVE_LIMIT = "docx_archive_limit"
    COMPRESSION_RATIO = "docx_compression_ratio"
    ACTIVE_CONTENT = "docx_active_content"
    EXTERNAL_RELATIONSHIP = "docx_external_relationship"
    UNSAFE_XML = "docx_unsafe_xml"
    MALFORMED = "docx_malformed"
    CHARACTER_LIMIT = "docx_character_limit"


class DocxParseError(Exception):
    def __init__(self, code: DocxParseCode) -> None:
        self.code = code
        super().__init__(code.value)


@dataclass(frozen=True, slots=True)
class DocxText:
    text: str
    hidden_text_removed: bool


def _checked_xml(data: bytes) -> ElementTree.Element:
    upper = data.upper()
    if any(marker in upper for marker in _FORBIDDEN_XML):
        raise DocxParseError(DocxParseCode.UNSAFE_XML)
    try:
        return ElementTree.fromstring(data)
    except ElementTree.ParseError:
        raise DocxParseError(DocxParseCode.MALFORMED) from None


def _is_hidden(run: ElementTree.Element) -> bool:
    properties = run.find(f"{_WORD}rPr")
    if properties is None:
        return False
    if properties.find(f"{_WORD}vanish") is not None:
        return True
    color = properties.find(f"{_WORD}color")
    if color is not None and color.get(f"{_WORD}val", "").upper() in {"FFFFFF", "FFF"}:
        return True
    size = properties.find(f"{_WORD}sz")
    if size is not None:
        try:
            return int(size.get(f"{_WORD}val", "")) < MIN_VISIBLE_HALF_POINTS
        except ValueError:
            raise DocxParseError(DocxParseCode.MALFORMED) from None
    return False


def parse_docx(
    document: bytes,
    *,
    input_limit: int = MAX_INPUT_BYTES,
    entry_limit: int = MAX_ZIP_ENTRIES,
    expanded_limit: int = MAX_EXPANDED_BYTES,
    ratio_limit: int = MAX_COMPRESSION_RATIO,
    character_limit: int = MAX_CHARACTERS,
) -> DocxText:
    """Validate all archive caps before reading or parsing any member."""
    if not isinstance(document, bytes):
        raise DocxParseError(DocxParseCode.MALFORMED)
    if len(document) > input_limit:
        raise DocxParseError(DocxParseCode.INPUT_TOO_LARGE)
    try:
        archive = zipfile.ZipFile(BytesIO(document))
        infos = archive.infolist()
    except (OSError, ValueError, zipfile.BadZipFile):
        raise DocxParseError(DocxParseCode.MALFORMED) from None

    with archive:
        if len(infos) > entry_limit or sum(info.file_size for info in infos) > expanded_limit:
            raise DocxParseError(DocxParseCode.ARCHIVE_LIMIT)
        for info in infos:
            if info.file_size and (not info.compress_size or info.file_size / info.compress_size > ratio_limit):
                raise DocxParseError(DocxParseCode.COMPRESSION_RATIO)

        lower_names = {info.filename.lower() for info in infos}
        if any(name.endswith("vbaproject.bin") or name.startswith("word/embeddings/") for name in lower_names):
            raise DocxParseError(DocxParseCode.ACTIVE_CONTENT)
        if "word/document.xml" not in lower_names:
            raise DocxParseError(DocxParseCode.MALFORMED)

        try:
            xml_members = {
                info.filename: archive.read(info)
                for info in infos
                if info.filename.lower().endswith((".xml", ".rels"))
            }
        except (OSError, RuntimeError, zipfile.BadZipFile, KeyError):
            raise DocxParseError(DocxParseCode.MALFORMED) from None

    parsed: dict[str, ElementTree.Element] = {
        name: _checked_xml(data) for name, data in xml_members.items()
    }
    for name, root in parsed.items():
        if name.lower().endswith(".rels"):
            for relationship in root.iter(f"{_PACKAGE_REL}Relationship"):
                if relationship.get("TargetMode", "").lower() == "external":
                    raise DocxParseError(DocxParseCode.EXTERNAL_RELATIONSHIP)

    root = next((value for name, value in parsed.items() if name.lower() == "word/document.xml"), None)
    if root is None:
        raise DocxParseError(DocxParseCode.MALFORMED)
    if root.find(f".//{_WORD}object") is not None:
        raise DocxParseError(DocxParseCode.ACTIVE_CONTENT)

    parts: list[str] = []
    count = 0
    hidden = False
    for run in root.iter(f"{_WORD}r"):
        texts = [node.text or "" for node in run.iter(f"{_WORD}t")]
        if _is_hidden(run):
            hidden = hidden or bool(texts)
            continue
        for text in texts:
            count += len(text)
            if count > character_limit:
                raise DocxParseError(DocxParseCode.CHARACTER_LIMIT)
            parts.append(text)
    return DocxText(text="".join(parts), hidden_text_removed=hidden)
