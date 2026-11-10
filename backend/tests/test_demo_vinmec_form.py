from pathlib import Path
import re
import xml.etree.ElementTree as ET
import zipfile

import pytest

from app.demo_data.generator import VINMEC_FORM_HEADERS, generate, generate_vinmec_form


NS = {"x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def _workbook(path: Path):
    with zipfile.ZipFile(path) as archive:
        strings = ["".join(node.itertext()) for node in
            ET.fromstring(archive.read("xl/sharedStrings.xml")).findall("x:si", NS)]
        book = ET.fromstring(archive.read("xl/workbook.xml"))
        names = [node.attrib["name"] for node in book.findall("x:sheets/x:sheet", NS)]
        sheet = ET.fromstring(archive.read("xl/worksheets/sheet1.xml"))
        rows = [[strings[int(cell.find("x:v", NS).text)] for cell in row.findall("x:c", NS)]
            for row in sheet.findall("x:sheetData/x:row", NS)]
        comments = ET.fromstring(archive.read("xl/worksheets/sheet2.xml"))
    return names, rows, comments


def test_headers_and_comments_sheet(tmp_path):
    names, rows, comments = _workbook(generate_vinmec_form(tmp_path))
    assert names == ["Hệ thống ứng tuyển online Vinme", "Comments"]
    assert rows[0] == VINMEC_FORM_HEADERS and len(rows[0]) == 36
    assert comments.find("x:sheetData", NS).find("x:row", NS) is None


def test_required_value_coverage(tmp_path):
    _, rows, _ = _workbook(generate_vinmec_form(tmp_path))
    data = [dict(zip(rows[0], row)) for row in rows[1:]]
    assert {row["Vị trí ứng tuyển thuộc Khối:"] for row in data} == {"Chuyên môn", "Hỗ trợ"}
    for block, position, department in (
        ("Chuyên môn", "(Khối Chuyên môn) Vị trí ứng tuyển:",
            "(Khối Chuyên môn) Khoa Anh/Chị muốn ứng tuyển"),
        ("Hỗ trợ", "Cụ thể vị trí Anh/Chị mong muốn ứng tuyển:",
            "(Khối Hỗ trợ) Phòng ban Anh/Chị muốn ứng tuyển:")):
        selected = [row for row in data if row["Vị trí ứng tuyển thuộc Khối:"] == block]
        assert len({row[position] for row in selected}) >= 3
        assert len({row[department] for row in selected}) >= 3
    assert {int(row["Số năm kinh nghiệm tại vị trí Anh/Chị ứng tuyển:"]) for row in data} >= {0, 30}
    assert {row["Bằng cấp cao nhất:"] for row in data} == {"Trung cấp", "Cao đẳng", "Đại học", "Sau đại học"}
    assert {row["Anh/Chị đã có Chứng chỉ hành nghề chưa?"] for row in data} == {"Có", "Chưa"}
    assert all(any(row[column] == "" for row in data) and any(row[column] for row in data)
        for column in ("Đánh giá CV", "Kết quả phỏng vấn"))
    assert {row["BẢO VỆ DỮ LIỆU CÁ NHÂN"] for row in data} == {"Có", "Không"}


def test_fake_formats_are_obvious(tmp_path):
    _, rows, _ = _workbook(generate_vinmec_form(tmp_path))
    data = [dict(zip(rows[0], row)) for row in rows[1:]]
    assert [row["Họ tên Anh/Chị:"] for row in data] == [
        f"Ứng viên Minh họa {number:04}" for number in range(1, 31)]
    assert all(row["EMAIL của Anh/Chị thường sử dụng:"].endswith("@example.invalid") for row in data)
    assert all(row["Số điện thoại Anh/Chị:"].startswith("000") for row in data)
    assert all(row["Số CMT/ CCCD:"].startswith("000") for row in data)
    assert all(row["Số giấy phép hành nghề:"].startswith("SYN-") for row in data)
    assert all(re.fullmatch(r"\d{2}/01/19\d{2}", row["Ngày tháng năm sinh:"]) for row in data)


def test_seed_is_deterministic(tmp_path):
    first = generate_vinmec_form(tmp_path / "one.xlsx", seed=7)
    second = generate_vinmec_form(tmp_path / "two.xlsx", seed=7)
    assert first.read_bytes() == second.read_bytes()


def test_row_count_bounds_and_size(tmp_path):
    for count in (1, 5000):
        path = generate_vinmec_form(tmp_path / f"{count}.xlsx", row_count=count)
        _, rows, _ = _workbook(path)
        assert len(rows) == count + 1
    assert (tmp_path / "5000.xlsx").stat().st_size < 10 * 1024 * 1024
    for count in (0, 5001):
        with pytest.raises(ValueError):
            generate_vinmec_form(tmp_path / f"bad-{count}.xlsx", row_count=count)


def test_existing_generator_output_is_unchanged(tmp_path):
    first = tmp_path / "one"
    second = tmp_path / "two"
    generate(first, seed=9)
    generate(second, seed=9)
    assert {path.relative_to(first): path.read_bytes() for path in first.rglob("*") if path.is_file()} == {
        path.relative_to(second): path.read_bytes() for path in second.rglob("*") if path.is_file()}
