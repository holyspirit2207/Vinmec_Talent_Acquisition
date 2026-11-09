from pathlib import Path
import zipfile

import pytest

from app.filesource import XlsxError, read_xlsx
from tests.filesource.xlsx_factory import make_xlsx


def test_reads_shared_inline_and_vietnamese_text(tmp_path: Path):
    path = make_xlsx(tmp_path / "synthetic.xlsx",
        [[("s", "0"), ("inlineStr", "Ghi chú")], [("s", "1"), ("inlineStr", "Tiếng Việt")]],
        shared=["Mã", "Ứng viên"])
    assert read_xlsx(path) == (["Mã", "Ghi chú"], [["Ứng viên", "Tiếng Việt"]])


def test_preserves_numbers_codes_long_numbers_and_dates(tmp_path: Path):
    path = make_xlsx(tmp_path / "synthetic.xlsx", [[("inlineStr", "code"), ("inlineStr", "long"), ("inlineStr", "date")],
        [("inlineStr", "00123"), ("n", "90071992547409931234567890"), ("n", "2026-11-09")]])
    assert read_xlsx(path)[1] == [["00123", "90071992547409931234567890", "2026-11-09"]]


def test_reads_booleans(tmp_path: Path):
    path = make_xlsx(tmp_path / "synthetic.xlsx", [[("inlineStr", "yes"), ("inlineStr", "no")],
                                                    [("b", "1"), ("b", "0")]])
    assert read_xlsx(path)[1] == [["TRUE", "FALSE"]]


def test_fills_blank_and_missing_cells(tmp_path: Path):
    path = make_xlsx(tmp_path / "synthetic.xlsx", [[("inlineStr", "a"), None, ("inlineStr", "c")],
                                                    [("inlineStr", "x"), None, ("inlineStr", "z")]])
    assert read_xlsx(path) == (["a", "", "c"], [["x", "", "z"]])


def test_empty_worksheet(tmp_path: Path):
    assert read_xlsx(make_xlsx(tmp_path / "synthetic.xlsx", [])) == ([], [])


def test_rejects_bad_zip(tmp_path: Path):
    path = tmp_path / "synthetic.xlsx"
    path.write_bytes(b"not a zip")
    with pytest.raises(XlsxError, match="invalid XLSX archive"):
        read_xlsx(path)


def test_rejects_missing_workbook(tmp_path: Path):
    path = tmp_path / "synthetic.xlsx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("placeholder.xml", "<x/>")
    with pytest.raises(XlsxError, match="missing or unreadable XLSX part"):
        read_xlsx(path)


def test_rejects_external_entity(tmp_path: Path):
    unsafe = '<!DOCTYPE x [<!ENTITY e SYSTEM "file:///synthetic">]><workbook/>'
    path = make_xlsx(tmp_path / "synthetic.xlsx", [], overrides={"xl/workbook.xml": unsafe})
    with pytest.raises(XlsxError, match="unsafe XML declaration"):
        read_xlsx(path)


@pytest.mark.parametrize("name", ["../unsafe.xml", "/absolute.xml", "xl\\unsafe.xml"])
def test_rejects_path_like_part_names(tmp_path: Path, name: str):
    path = make_xlsx(tmp_path / "synthetic.xlsx", [])
    with zipfile.ZipFile(path, "a") as archive:
        archive.writestr(name, "<x/>")
    with pytest.raises(XlsxError, match="unsafe XLSX part name"):
        read_xlsx(path)


def test_rejects_zip_bomb_ratio(tmp_path: Path):
    path = make_xlsx(tmp_path / "synthetic.xlsx", [])
    with zipfile.ZipFile(path, "a", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("xl/large.xml", b"0" * 100_000)
    with pytest.raises(XlsxError, match="compression ratio exceeds limit"):
        read_xlsx(path)
