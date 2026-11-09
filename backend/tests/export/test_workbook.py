import zipfile
from datetime import datetime, timezone
from app.contracts import CandidateDossier, ExportManifest, ResultStatus
from app.export.workbook import TRUNCATION_MARKER, safe_cell, write_workbook
from tests.export.fakes import snapshot


def test_workbook_has_two_sheets_literal_text_and_truncation(tmp_path):
    snap = snapshot(1, (0,))
    dossier = CandidateDossier(sheet_id="sheet", row_id="r1", candidate_code="=literal", source_row_number=1,
        status=ResultStatus.complete, fields=snap.rows[0].cells, attachments=[], folder="candidates/x")
    manifest = ExportManifest(export_id="x", sheet_id="sheet", created_at=datetime.now(timezone.utc),
                              status=ResultStatus.complete, dossiers=[dossier])
    path = tmp_path / "x.xlsx"; write_workbook(path, snap, manifest)
    with zipfile.ZipFile(path) as archive:
        workbook = archive.read("xl/workbook.xml").decode()
        sheet = archive.read("xl/worksheets/sheet1.xml").decode()
    assert "Candidates" in workbook and "Attachments" in workbook
    assert 't="inlineStr"' in sheet and "<f>" not in sheet
    assert safe_cell("x" * 40000).endswith(TRUNCATION_MARKER)
