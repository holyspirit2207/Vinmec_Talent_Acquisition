import json
from pathlib import Path
import re
import zipfile
import xml.etree.ElementTree as ET

from app.demo_data.generator import MARKER, PDF_MARKER, generate, main
from app.filesource.source import FileSource


def _manifest(path: Path, seed: int = 2207):
    return json.loads(generate(path, seed).read_text(encoding="utf-8"))


def test_m3_synth_deterministic_seed(tmp_path):
    first, second = tmp_path / "one", tmp_path / "two"
    _manifest(first, 7); _manifest(second, 7)
    assert {p.relative_to(first): p.read_bytes() for p in first.rglob("*") if p.is_file()} == {
        p.relative_to(second): p.read_bytes() for p in second.rglob("*") if p.is_file()}


def test_m3_synth_workbook_parsed_by_filesource(tmp_path):
    manifest = _manifest(tmp_path / "data")
    root = tmp_path / "data"
    snapshot = FileSource(root / manifest["workbook"], root).fetch_snapshot("synthetic")
    rows = [row for row in snapshot.rows if not row.is_placeholder]
    assert len(rows) == 12
    assert {row.candidate_code: sorted(item.name for item in row.attachment_listing.attachments)
        for row in rows} == {code: sorted(Path(name).name for name in names)
        for code, names in manifest["expected_candidate_to_attachments"].items()}


def test_m3_synth_cvs_valid_and_marked(tmp_path):
    manifest = _manifest(tmp_path / "data"); root = tmp_path / "data"
    for name in manifest["files"]:
        path = root / name
        if path.suffix == ".pdf" and "synthetic-corrupt" not in name:
            assert path.read_bytes().startswith(b"%PDF-") and PDF_MARKER.encode() in path.read_bytes()
        elif path.suffix == ".docx":
            with zipfile.ZipFile(path) as archive:
                assert MARKER.encode() in archive.read("word/document.xml")


def test_m3_synth_messy_variants_present(tmp_path):
    root = tmp_path / "data"
    manifest = _manifest(root)
    expected = {"vietnamese_diacritics_odd_spacing_filename", "mixed_case_name",
        "duplicate_candidate_name", "candidate_without_cv", "cv_without_matching_candidate",
        "docx_table_broken_lines", "pdf_out_of_order_text_objects", "truncated_pdf"}
    assert expected == set(manifest["messy_variants"])
    assert all((root / name).exists() for names in manifest["messy_variants"].values()
        for name in names if name.startswith("GIA-") and "/" in name)

    variants = manifest["messy_variants"]
    odd_name = Path(variants["vietnamese_diacritics_odd_spacing_filename"][0]).name
    assert "ồ" in odd_name and "   " in odd_name

    mixed_names = [Path(name).name for name in variants["mixed_case_name"]]
    assert any(name != name.lower() and name != name.upper() for name in mixed_names)
    duplicates = [Path(name) for name in variants["duplicate_candidate_name"]]
    assert len(duplicates) == 2 and len({path.parent for path in duplicates}) == 1
    assert duplicates[0].stem.casefold() == duplicates[1].stem.casefold()

    assert manifest["expected_candidate_to_attachments"]["GIA-012"] == []
    unmatched = Path(variants["cv_without_matching_candidate"][0])
    assert unmatched.parent.name not in manifest["expected_candidate_to_attachments"]

    table_path = root / variants["docx_table_broken_lines"][0]
    with zipfile.ZipFile(table_path) as archive:
        document = archive.read("word/document.xml")
    word = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    table = ET.fromstring(document).find(f".//{{{word}}}tbl")
    assert table is not None
    assert ["".join(node.itertext()) for node in table.findall(f".//{{{word}}}p")] == [
        "Kỹ", "năng giả bị ngắt dòng"]

    pdf = (root / variants["pdf_out_of_order_text_objects"][0]).read_bytes()
    assert pdf.count(b"BT /F1") == 3 and pdf.count(b" Tj ET") == 3
    assert pdf.index(b"OUT-OF-ORDER SECOND") < pdf.index(b"OUT-OF-ORDER FIRST")
    assert b"72 700 Td (OUT-OF-ORDER SECOND)" in pdf
    assert b"72 730 Td (OUT-OF-ORDER FIRST)" in pdf

    corrupt = (root / variants["truncated_pdf"][0]).read_bytes()
    assert corrupt.startswith(b"%PDF-") and b"%%EOF" not in corrupt


def test_m3_synth_refuses_output_in_repo(tmp_path, capsys):
    repo_output = Path(__file__).resolve().parents[2] / "GIA-test-output"
    assert main(["--out", str(repo_output)]) != 0
    assert "ngoài repository" in capsys.readouterr().err
    assert not repo_output.exists()


def test_m3_synth_contact_details_reserved(tmp_path):
    manifest = _manifest(tmp_path / "data")
    assert all(item["email"].endswith("@example.invalid") for item in manifest["candidates"])
    assert all(re.fullmatch(r"0000-000-\d{3}", item["phone"]) for item in manifest["candidates"])
    assert all("Giả" in item["name"] for item in manifest["candidates"])
