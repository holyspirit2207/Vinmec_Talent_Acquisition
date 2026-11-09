"""Small dependency-free XLSX writer for the two contracted worksheets."""

from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape, quoteattr
import zipfile

from app.contracts import CandidateDossier, ExportManifest, ImportSnapshot

CELL_LIMIT = 32767
TRUNCATION_MARKER = "… [TRUNCATED]"


def safe_cell(value: object) -> str:
    text = "" if value is None else str(value)
    if len(text) > CELL_LIMIT:
        text = text[: CELL_LIMIT - len(TRUNCATION_MARKER)] + TRUNCATION_MARKER
    return text


def _column_name(number: int) -> str:
    result = ""
    while number:
        number, rem = divmod(number - 1, 26)
        result = chr(65 + rem) + result
    return result


def _sheet(rows: list[list[object]], hyperlinks: dict[tuple[int, int], str],
           shared_index) -> tuple[str, str | None]:
    xml_rows = []
    for rno, row in enumerate(rows, 1):
        cells = []
        for cno, value in enumerate(row, 1):
            ref, text = f"{_column_name(cno)}{rno}", safe_cell(value)
            cells.append(f'<c r="{ref}" t="s"><v>{shared_index(text)}</v></c>')
        xml_rows.append(f'<row r="{rno}">{"".join(cells)}</row>')
    links, relationships = [], []
    for number, ((row, col), target) in enumerate(hyperlinks.items(), 1):
        ref = f"{_column_name(col)}{row}"
        links.append(f'<hyperlink ref="{ref}" r:id="rId{number}"/>')
        relationships.append('<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" Target=%s TargetMode="External"/>' % (number, quoteattr(target)))
    link_xml = f'<hyperlinks>{"".join(links)}</hyperlinks>' if links else ""
    sheet = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheetData>%s</sheetData>%s</worksheet>' % ("".join(xml_rows), link_xml)
    rels = None if not relationships else '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">%s</Relationships>' % "".join(relationships)
    return sheet, rels


def write_workbook(path: Path, snapshot: ImportSnapshot, manifest: ExportManifest) -> None:
    source_headers = [column.title for column in sorted(snapshot.columns, key=lambda item: item.position)]
    extra = ["sheet_id", "row_id", "candidate_code", "row_number", "folder", "attachments_total",
             "downloaded", "external", "failed", "export_status"]
    candidates: list[list[object]] = [source_headers + extra]
    candidate_links: dict[tuple[int, int], str] = {}
    by_row = {dossier.row_id: dossier for dossier in manifest.dossiers}
    for row in snapshot.rows:
        if row.is_placeholder or row.row_id not in by_row:
            continue
        dossier = by_row[row.row_id]
        cells = {cell.column_id: cell for cell in row.cells}
        values = []
        for column in sorted(snapshot.columns, key=lambda item: item.position):
            cell = cells.get(column.column_id)
            values.append(None if cell is None else cell.raw_value)
        downloaded = sum(a.attachment_status and a.attachment_status.value in {"downloaded", "cached"} for a in dossier.attachments)
        external = sum(a.attachment_status and a.attachment_status.value == "external_link" for a in dossier.attachments)
        failed = sum(a.status.value != "complete" for a in dossier.attachments)
        candidates.append(values + [snapshot.sheet_id, row.row_id, row.candidate_code, row.row_number,
                          dossier.folder or "", len(dossier.attachments), downloaded, external, failed, dossier.status.value])
        if dossier.folder:
            candidate_links[(len(candidates), len(source_headers) + 5)] = dossier.folder + "/"

    headers = ["row_id", "attachment_id", "parent_type", "original_name", "attachment_type",
               "path_or_url", "bytes", "sha256", "error", "status"]
    attachments: list[list[object]] = [headers]
    attachment_links: dict[tuple[int, int], str] = {}
    for dossier in manifest.dossiers:
        for item in dossier.attachments:
            location = item.relative_path or item.external_url or ""
            attachments.append([dossier.row_id, item.attachment_id, item.parent_type or "", item.original_name,
                                item.attachment_type or "", location, item.size_bytes or "", item.sha256 or "",
                                item.error.code if item.error else "", item.attachment_status.value if item.attachment_status else ""])
            if location:
                attachment_links[(len(attachments), 6)] = location
    shared, indexes = [], {}
    def shared_index(value: str) -> int:
        if value not in indexes:
            indexes[value] = len(shared); shared.append(value)
        return indexes[value]
    sheets = [_sheet(candidates, candidate_links, shared_index),
              _sheet(attachments, attachment_links, shared_index)]
    content = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>'
    rootrels = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>'
    workbook = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Candidates" sheetId="1" r:id="rId1"/><sheet name="Attachments" sheetId="2" r:id="rId2"/></sheets></workbook>'
    wbrels = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/><Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/></Relationships>'
    shared_xml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="%d" uniqueCount="%d">%s</sst>' % (sum(len(row) for row in candidates + attachments), len(shared), "".join(f'<si><t xml:space="preserve">{escape(value).replace(chr(13), "&#13;")}</t></si>' for value in shared))
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
        archive.writestr("[Content_Types].xml", content); archive.writestr("_rels/.rels", rootrels)
        archive.writestr("xl/workbook.xml", workbook); archive.writestr("xl/_rels/workbook.xml.rels", wbrels)
        archive.writestr("xl/sharedStrings.xml", shared_xml)
        for index, (sheet, rels) in enumerate(sheets, 1):
            archive.writestr(f"xl/worksheets/sheet{index}.xml", sheet)
            if rels: archive.writestr(f"xl/worksheets/_rels/sheet{index}.xml.rels", rels)
