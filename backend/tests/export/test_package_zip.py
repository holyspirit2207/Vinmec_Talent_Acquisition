import hashlib
import json
import zipfile
import xml.etree.ElementTree as ET
from tests.export.fakes import attachment, snapshot


def test_baseline_zip_layout_hashes_hyperlinks_and_sheet_placement(service_factory, tmp_path):
    snap = snapshot()
    sheet_item = attachment(99, "sheet", parent_type="SHEET", parent_id="sheet")
    snap = snap.model_copy(update={"sheet_attachments": [sheet_item],
        "counts": snap.counts.model_copy(update={"sheet_attachments": 1})})
    result = service_factory()[0].run(snap)
    extracted = tmp_path / "fresh-extract"
    with zipfile.ZipFile(result.zip_path) as archive:
        names = archive.namelist()
        assert "candidates.xlsx" in names and "manifest.json" in names
        assert len([name for name in names if name.endswith("dossier.json")]) == 4
        files = [name for name in names if name.endswith(".pdf")]
        assert len(files) == 10
        assert all(not name.startswith("/") and ".." not in name.split("/") for name in names)
        archive.extractall(extracted)
        manifest = json.loads(archive.read("manifest.json"))
        assert [item["attachment_id"] for item in manifest["sheet_attachments"]] == ["a99"]
        assert not any("a99__" in name for name in names)
        for dossier in manifest["dossiers"]:
            for item in dossier["attachments"]:
                if item.get("relative_path"):
                    assert hashlib.sha256(archive.read(item["relative_path"])).hexdigest() == item["sha256"]
    workbook = extracted / "candidates.xlsx"
    with zipfile.ZipFile(workbook) as archive:
        rel_names = [name for name in archive.namelist()
                     if name.startswith("xl/worksheets/_rels/") and name.endswith(".rels")]
        targets = []
        for name in rel_names:
            root = ET.fromstring(archive.read(name))
            targets.extend(node.attrib["Target"] for node in root)
    assert len(targets) == 14  # 4 candidate folders and 10 downloaded files.
    for target in targets:
        assert not target.startswith(("/", "\\")) and ".." not in target.replace("\\", "/").split("/")
        assert (extracted / target.rstrip("/")).exists()
