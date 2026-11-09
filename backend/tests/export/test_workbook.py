import json
import zipfile
import xml.etree.ElementTree as ET

from app.contracts import SourceCell, SourceColumn
from app.export.workbook import CELL_LIMIT, TRUNCATION_MARKER, safe_cell
from tests.export.fakes import snapshot

NS = {"x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def _full_snapshot():
    snap = snapshot()
    columns = [SourceColumn(column_id=f"c{index}", title=f"Column {index + 1}",
                            column_type="TEXT_NUMBER", position=index) for index in range(36)]
    special = ["=literal", "+literal", "-literal", "@literal", "\tliteral", "\rliteral",
               "0012345678", "900719925474099312345678901234567890"]
    long_value = "đầy đủ" * 6000
    rows = []
    for row_index, row in enumerate(snap.rows):
        if row.is_placeholder:
            rows.append(row); continue
        values = [f"value-{row_index}-{index}" for index in range(36)]
        if row_index == 0:
            values[:len(special)] = special
            values[-1] = long_value
        rows.append(row.model_copy(update={"cells": [SourceCell(column_id=f"c{index}", raw_value=value)
                                                       for index, value in enumerate(values)]}))
    return snap.model_copy(update={"sheet_id": "900719925474099312345678901234567890",
                                   "columns": columns, "rows": rows}), long_value, special


def test_workbook_contract_and_ooxml_round_trip(service_factory):
    snap, long_value, special = _full_snapshot()
    result = service_factory()[0].run(snap)
    with zipfile.ZipFile(result.export_dir / "candidates.xlsx") as archive:
        xml_names = [name for name in archive.namelist() if name.endswith((".xml", ".rels"))]
        parsed = {name: ET.fromstring(archive.read(name)) for name in xml_names}
        assert {"[Content_Types].xml", "_rels/.rels", "xl/workbook.xml",
                "xl/_rels/workbook.xml.rels", "xl/sharedStrings.xml",
                "xl/worksheets/sheet1.xml", "xl/worksheets/sheet2.xml"}.issubset(parsed)
        shared = [node.text or "" for node in parsed["xl/sharedStrings.xml"].findall("x:si/x:t", NS)]
        candidates = parsed["xl/worksheets/sheet1.xml"]
        attachments = parsed["xl/worksheets/sheet2.xml"]
        candidate_rows = candidates.findall("x:sheetData/x:row", NS)
        attachment_rows = attachments.findall("x:sheetData/x:row", NS)
        assert len(candidate_rows[0].findall("x:c", NS)) == 46
        assert len(attachment_rows) == 11
        assert all(cell.attrib.get("t") == "s" for root in (candidates, attachments)
                   for cell in root.findall(".//x:c", NS))
        assert all(value in shared for value in special)
        assert "900719925474099312345678901234567890" in shared
        assert all(root.find(".//x:f", NS) is None for root in (candidates, attachments))
        assert candidates.find("x:hyperlinks/x:hyperlink", NS) is not None
        assert attachments.find("x:hyperlinks/x:hyperlink", NS) is not None
        assert all(0 <= int(cell.find("x:v", NS).text) < len(shared)
                   for root in (candidates, attachments) for cell in root.findall(".//x:c", NS))
    dossiers = [json.loads(path.read_text()) for path in result.export_dir.rglob("dossier.json")]
    assert any(cell["raw_value"] == long_value for dossier in dossiers for cell in dossier["fields"])
    assert long_value not in shared and any(value.endswith(TRUNCATION_MARKER) for value in shared)
    assert len(safe_cell(long_value)) == CELL_LIMIT
