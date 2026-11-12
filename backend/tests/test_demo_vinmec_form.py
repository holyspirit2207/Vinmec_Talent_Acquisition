import hashlib
from pathlib import Path
import re
import xml.etree.ElementTree as ET
import zipfile

import pytest

from app.demo_data.generator import generate, generate_form_demo, generate_vinmec_form, main


NS = {"x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
EXPECTED_HEADERS = [
    "Primary Column", "Ngày nộp CV", "Đánh giá CV", "Kết quả phỏng vấn",
    "Bệnh viện mong muốn làm việc:", "Vị trí ứng tuyển thuộc Khối:",
    "(Khối Chuyên môn) Vị trí ứng tuyển:",
    "(Khối Chuyên môn) Khoa Anh/Chị muốn ứng tuyển",
    "(Khối Hỗ trợ) Phòng ban Anh/Chị muốn ứng tuyển:",
    "Cụ thể vị trí Anh/Chị mong muốn ứng tuyển:", "Họ tên Anh/Chị:",
    "Số giấy phép hành nghề:", "Tóm tắt về kinh nghiệm của Anh/Chị:",
    "Số năm kinh nghiệm tại vị trí Anh/Chị ứng tuyển:", "Bằng cấp cao nhất:",
    "EMAIL của Anh/Chị thường sử dụng:", "Số điện thoại Anh/Chị:",
    "Địa chỉ hiện tại:", "Anh/Chị đã có Chứng chỉ hành nghề chưa?", "Giới tính:",
    "Chuyên ngành đào tạo:", "Anh/Chị đã từng ứng tuyển vào Vinmec chưa?",
    "Ngày tháng năm sinh:", "Số CMT/ CCCD:", "Tên trường học:",
    "Thời gian dự kiến hoàn thiện Chứng chỉ hành nghề:",
    "Ngày cấp giấy phép hành nghề:", "CME/CNE/SPECIALIST CERTIFICATE:",
    "Thời gian có thể nhận việc:", "Thu nhập hiện tại của Anh/Chị? (Triệu)",
    "Thu nhập mong muốn của Anh/Chị? (Triệu)",
    "Anh/Chị biết đến tin tuyển dụng qua kênh nào?", "Nơi làm việc của CBNV:",
    "Thông tin CBNV:", "BẢO VỆ DỮ LIỆU CÁ NHÂN",
    "Hình thức làm việc Anh/Chị mong muốn:",
]
BASE_GENERATOR_SHA256 = {
    "GIA-001/GIA-CV-sach.pdf": "d748ec278234309b078cadfbea2b1d8a4edaaa2d19c8ebdce650875e93f86209",
    "GIA-002/GIA-CV-sach.docx": "7db27d59770583198d738aeb4ec248798d0cab17d878c96575a0c1c84efd263e",
    "GIA-003/GIA-Hồ sơ   cách lạ.pdf": "e1d4ab8395fd08ca2a5377baf62f6b2c683883300381935d1fdaff646ea1db81",
    "GIA-004/GIA-cv-UNG-VIEN-GIA.docx": "02f4097fb028fc82a6c7d1d1efc9aeac62e91799a62821517771ce0ae3290225",
    "GIA-005/GIA-CV-Ứng-Viên-Giả-Mây-Lam.pdf": "4f7e831890b771c560ce3b90cd3b2337092cf0a57892f459bc558828f6ef1deb",
    "GIA-005/GIA-CV-ứng-viên-giả-mây-lam.docx": "c3c706ce39b6562d89f30c96eaac52ee4c177e8aec61ba52584477931d4b1b45",
    "GIA-006/GIA-CV-bang-va-ngat-dong.docx": "f0bdd5060230f0e037731d06d14372313815a79e03f1b9779159b864fe713b9b",
    "GIA-007/GIA-CV-thu-tu-doi.pdf": "876be2e47e348c08d80f26d275aa2b8df9835b8dc3ddfa3d41228c844ccedf95",
    "GIA-008/GIA-CV-sach-08.pdf": "999645d15df767001b32fff0778690b876fa14f147d6a7527effcc345a49c3ec",
    "GIA-009/GIA-CV-sach-09.docx": "aea10f6d9797b20bec19f160d689ff888f8435115dcb46628ea0bd99581a98e3",
    "GIA-010/GIA-CV-sach-10.pdf": "f586e355c56e5342575d9a77d33034378b6dbe1775287c53856fcb6d64877ab1",
    "GIA-011/GIA-CV-sach-11.docx": "f1ce904230d11d470b1bbe4496284ea660f612090bce421b7d50bac57f40d2f1",
    "GIA-011/GIA-synthetic-corrupt.pdf": "4357af84b7fd7159acc677fd5522dafb962caf0a4a5fa8c0e397fffba4d3463d",
    "GIA-KHONG-KHOP/GIA-CV-khong-co-ung-vien.pdf": "d3a9db2e6a447750b6c8a4f52af4c8b7fadf42ec0b47f96340424bffb17136cc",
    "GIA-danh-sach-ung-vien.xlsx": "ec9399324bd750dc569fc1a8d5fda19e06b9e623a1557ec8efce6a29756192df",
    "manifest.json": "ce8fa4c5b105dc868dae0362d9a4504f1ad96ec42ff8defad7bfda3b9ff4d2c0",
}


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
    assert rows[0] == EXPECTED_HEADERS and len(rows[0]) == 36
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
    root = tmp_path / "data"
    generate(root, seed=9)
    assert {str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in root.rglob("*") if path.is_file()} == BASE_GENERATOR_SHA256


def test_form_demo_cli(tmp_path, capsys):
    assert main(["--form-demo", "--out", str(tmp_path / "pack"), "--seed", "7"]) == 0
    assert (tmp_path / "pack/GIA-he-thong-ung-tuyen-online-Vinmec.xlsx").exists()
    assert "SYNTHETIC" in capsys.readouterr().out


def test_form_demo_names_are_distinct_and_dates_are_not_future(tmp_path):
    _, rows, _ = _workbook(generate_form_demo(tmp_path / "pack"))
    data = [dict(zip(rows[0], row)) for row in rows[1:]]
    assert len({row["Họ tên Anh/Chị:"] for row in data}) == len(data)
    assert {row["Ngày nộp CV"] for row in data} == {"01/11/2026"}
