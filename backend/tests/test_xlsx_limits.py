import random
import zipfile

import pytest

from app.demo_data.generator import generate_vinmec_form
from app.filesource.xlsx import XlsxError, _MAX_PART, _MAX_RATIO, _MAX_TOTAL, read_xlsx


def _rewrite_sheet(source, target, sheet):
    with zipfile.ZipFile(source) as original, zipfile.ZipFile(
            target, "w", compression=zipfile.ZIP_DEFLATED) as rewritten:
        for info in original.infolist():
            rewritten.writestr(info.filename,
                sheet if info.filename == "xl/worksheets/sheet1.xml" else original.read(info))
    return target


def test_xlsx_limits_accept_real_size_safe_sheet(tmp_path):
    source = generate_vinmec_form(tmp_path / "source.xlsx", row_count=1)
    with zipfile.ZipFile(source) as archive:
        sheet = archive.read("xl/worksheets/sheet1.xml")
    padding = random.Random(94).randbytes(20 * 1024 * 1024).translate(
        bytes.maketrans(bytes(range(256)), (b"ACGT" * 64)))
    workbook = _rewrite_sheet(source, tmp_path / "large.xlsx",
        sheet.replace(b"</worksheet>", b"<!--" + padding + b"--></worksheet>"))

    with zipfile.ZipFile(workbook) as archive:
        info = archive.getinfo("xl/worksheets/sheet1.xml")
        assert 20 * 1024 * 1024 < info.file_size < 21 * 1024 * 1024
        assert info.file_size < info.compress_size * _MAX_RATIO
    assert len(read_xlsx(workbook)[1]) == 1


def test_xlsx_limits_refuse_part_above_64_mib(tmp_path):
    source = generate_vinmec_form(tmp_path / "source.xlsx", row_count=1)
    with zipfile.ZipFile(source) as archive:
        sheet = archive.read("xl/worksheets/sheet1.xml")
    workbook = _rewrite_sheet(source, tmp_path / "oversized.xlsx",
        sheet.replace(b"</worksheet>", b"<!--" + b"x" * (_MAX_PART + 1) + b"--></worksheet>"))

    with pytest.raises(XlsxError, match="part exceeds size limit"):
        read_xlsx(workbook)


def test_xlsx_safety_thresholds_remain_exact():
    assert (_MAX_PART, _MAX_TOTAL, _MAX_RATIO) == (
        64 * 1024 * 1024, 256 * 1024 * 1024, 100)
