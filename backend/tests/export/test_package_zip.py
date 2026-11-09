import hashlib
import json
import zipfile
from tests.export.fakes import snapshot


def test_baseline_zip_layout_and_hashes(service_factory):
    result = service_factory()[0].run(snapshot())
    with zipfile.ZipFile(result.zip_path) as archive:
        names = archive.namelist()
        assert "candidates.xlsx" in names and "manifest.json" in names
        assert len([name for name in names if name.endswith("dossier.json")]) == 4
        files = [name for name in names if name.endswith(".pdf")]
        assert len(files) == 10
        assert all(not name.startswith("/") and ".." not in name.split("/") for name in names)
        manifest = json.loads(archive.read("manifest.json"))
        for dossier in manifest["dossiers"]:
            for item in dossier["attachments"]:
                if item.get("relative_path"):
                    assert hashlib.sha256(archive.read(item["relative_path"])).hexdigest() == item["sha256"]
