"""Small, defensive XLSX first-worksheet reader."""

from __future__ import annotations

from pathlib import Path, PurePosixPath
import re
import zipfile
import xml.etree.ElementTree as ET

_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PACKAGE_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_NS = {"x": _MAIN, "r": _PACKAGE_REL}
_MAX_PART = 64 * 1024 * 1024
_MAX_TOTAL = 256 * 1024 * 1024
_MAX_RATIO = 100


class XlsxError(ValueError):
    """The XLSX file is invalid or unsafe."""


def _safe_name(name: str) -> bool:
    path = PurePosixPath(name)
    return bool(name) and "\\" not in name and not path.is_absolute() and ".." not in path.parts


def _xml(archive: zipfile.ZipFile, name: str) -> ET.Element:
    try:
        data = archive.read(name)
    except (KeyError, OSError, RuntimeError, zipfile.BadZipFile) as exc:
        raise XlsxError(f"missing or unreadable XLSX part: {name}") from exc
    if re.search(br"<!\s*(?:DOCTYPE|ENTITY)\b", data.replace(b"\x00", b""), re.IGNORECASE):
        raise XlsxError(f"unsafe XML declaration in XLSX part: {name}")
    try:
        return ET.fromstring(data)
    except ET.ParseError as exc:
        raise XlsxError(f"invalid XML in XLSX part: {name}") from exc


def _validate_archive(archive: zipfile.ZipFile) -> None:
    total = 0
    for info in archive.infolist():
        if not _safe_name(info.filename):
            raise XlsxError("unsafe XLSX part name")
        if info.file_size > _MAX_PART:
            raise XlsxError("XLSX part exceeds size limit")
        total += info.file_size
        if total > _MAX_TOTAL:
            raise XlsxError("XLSX archive exceeds size limit")
        if info.file_size and info.compress_size == 0:
            raise XlsxError("invalid XLSX compression size")
        if info.compress_size and info.file_size > info.compress_size * _MAX_RATIO:
            raise XlsxError("XLSX compression ratio exceeds limit")


def _worksheet_name(archive: zipfile.ZipFile) -> str:
    workbook = _xml(archive, "xl/workbook.xml")
    sheet = workbook.find("x:sheets/x:sheet", {"x": _MAIN})
    if sheet is None:
        raise XlsxError("workbook has no worksheet")
    relationship_id = sheet.get(f"{{{_REL}}}id")
    relationships = _xml(archive, "xl/_rels/workbook.xml.rels")
    relation = next((node for node in relationships.findall("r:Relationship", _NS)
                     if node.get("Id") == relationship_id), None)
    if relation is None or relation.get("TargetMode") == "External":
        raise XlsxError("first worksheet relationship is missing or external")
    target = relation.get("Target", "")
    name = str(PurePosixPath("xl") / target)
    if not _safe_name(target) or not name.startswith("xl/"):
        raise XlsxError("unsafe worksheet target")
    return name


def _shared_strings(archive: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in archive.namelist():
        return []
    root = _xml(archive, "xl/sharedStrings.xml")
    return ["".join(node.text or "" for node in item.iter(f"{{{_MAIN}}}t"))
            for item in root.findall("x:si", {"x": _MAIN})]


def _column(reference: str) -> int:
    letters = reference.rstrip("0123456789")
    if (not letters or len(letters) > 3
            or any(not "A" <= char <= "Z" for char in letters)):
        raise XlsxError("invalid cell reference")
    number = 0
    for char in letters:
        number = number * 26 + ord(char) - 64
    if number > 16_384:
        raise XlsxError("cell reference exceeds XLSX column limit")
    return number - 1


def _cell_value(cell: ET.Element, shared: list[str]) -> str:
    kind = cell.get("t")
    if kind == "inlineStr":
        inline = cell.find("x:is", {"x": _MAIN})
        return "" if inline is None else "".join(
            node.text or "" for node in inline.iter(f"{{{_MAIN}}}t"))
    value = cell.findtext("x:v", default="", namespaces={"x": _MAIN})
    if kind == "s":
        try:
            index = int(value)
            if not 0 <= index < len(shared):
                raise IndexError
            return shared[index]
        except (ValueError, IndexError) as exc:
            raise XlsxError("invalid shared string index") from exc
    if kind == "b":
        if value not in {"0", "1"}:
            raise XlsxError("invalid boolean cell")
        return "TRUE" if value == "1" else "FALSE"
    return value


def read_xlsx(path: Path | str) -> tuple[list[str], list[list[str]]]:
    """Return the first row as headers and remaining rows as string values."""
    try:
        with zipfile.ZipFile(path) as archive:
            _validate_archive(archive)
            shared = _shared_strings(archive)
            sheet = _xml(archive, _worksheet_name(archive))
    except (OSError, zipfile.BadZipFile) as exc:
        raise XlsxError("invalid XLSX archive") from exc

    rows: list[list[str]] = []
    width = 0
    for row in sheet.findall("x:sheetData/x:row", {"x": _MAIN}):
        values: dict[int, str] = {}
        for cell in row.findall("x:c", {"x": _MAIN}):
            index = _column(cell.get("r", ""))
            values[index] = _cell_value(cell, shared)
            width = max(width, index + 1)
        rows.append([values.get(index, "") for index in range(width)])
    if not rows:
        return [], []
    return rows[0] + [""] * (width - len(rows[0])), [
        row + [""] * (width - len(row)) for row in rows[1:]
    ]
