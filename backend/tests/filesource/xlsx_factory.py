"""Synthetic OOXML fixtures for XLSX reader tests."""

from pathlib import Path
from xml.sax.saxutils import escape
import zipfile


def make_xlsx(path: Path, rows: list[list[tuple[str, str] | None]], *, shared: list[str] | None = None,
              overrides: dict[str, str | bytes] | None = None) -> Path:
    shared = shared or []
    workbook = '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="First" sheetId="1" r:id="rId1"/></sheets></workbook>'
    relationships = '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>'
    xml_rows = []
    for row_number, row in enumerate(rows, 1):
        cells = []
        for column, item in enumerate(row):
            if item is None:
                continue
            kind, value = item
            reference = f"{chr(65 + column)}{row_number}"
            if kind == "inlineStr":
                cells.append(f'<c r="{reference}" t="inlineStr"><is><t>{escape(value)}</t></is></c>')
            else:
                cells.append(f'<c r="{reference}" t="{kind}"><v>{escape(value)}</v></c>')
        xml_rows.append(f'<row r="{row_number}">{"".join(cells)}</row>')
    sheet = '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>%s</sheetData></worksheet>' % "".join(xml_rows)
    parts: dict[str, str | bytes] = {
        "xl/workbook.xml": workbook,
        "xl/_rels/workbook.xml.rels": relationships,
        "xl/worksheets/sheet1.xml": sheet,
    }
    if shared:
        parts["xl/sharedStrings.xml"] = '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">%s</sst>' % "".join(
            f"<si><t>{escape(value)}</t></si>" for value in shared)
    parts.update(overrides or {})
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, value in parts.items():
            archive.writestr(name, value)
    return path
