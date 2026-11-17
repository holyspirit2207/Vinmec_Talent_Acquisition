"""Generate deterministic, invented candidate data without third-party packages."""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
from pathlib import Path
import random
import stat
import sys
from xml.sax.saxutils import escape
import zipfile

from app.ai.synthetic_gate import KEY_FILENAME, MARKER_PREFIX

MARKER = "DỮ LIỆU GIẢ / SYNTHETIC"
PDF_MARKER = "DU LIEU GIA / SYNTHETIC"
REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
_ZIP_TIME = (2020, 1, 1, 0, 0, 0)

VINMEC_FORM_HEADERS = [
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

_NAMES = [
    "Ứng Viên Giả Mây Lam", "Ứng Viên Giả Nắng Hồng", "Ứng Viên Giả Gió Biếc",
    "Ứng Viên Giả Sao Khuya", "Ứng Viên Giả Trăng Non", "Ứng Viên Giả Mưa Xuân",
    "Ứng Viên Giả Cát Trắng", "Ứng Viên Giả Lá Tím", "Ứng Viên Giả Sương Mai",
    "Ứng Viên Giả Đồi Xanh", "Ứng Viên Giả Sóng Bạc", "Ứng Viên Giả Mây Cam",
]


def _zip(path: Path, parts: dict[str, str]) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in parts.items():
            info = zipfile.ZipInfo(name, _ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o600 << 16
            archive.writestr(info, content.encode("utf-8"))


def _column_name(number: int) -> str:
    name = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        name = chr(65 + remainder) + name
    return name


def _xlsx(path: Path, rows: list[list[str]], *, sheet_name: str = "Candidates",
        empty_sheets: tuple[str, ...] = ()) -> None:
    shared: list[str] = []
    indexes: dict[str, int] = {}
    def index(value: str) -> int:
        if value not in indexes:
            indexes[value] = len(shared)
            shared.append(value)
        return indexes[value]
    xml_rows = []
    for row_number, row in enumerate(rows, 1):
        cells = []
        for column_number, value in enumerate(row, 1):
            column = _column_name(column_number)
            cells.append(f'<c r="{column}{row_number}" t="s"><v>{index(value)}</v></c>')
        xml_rows.append(f'<row r="{row_number}">{"".join(cells)}</row>')
    sheet = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(xml_rows)}</sheetData></worksheet>')
    strings = "".join(f'<si><t xml:space="preserve">{escape(value)}</t></si>' for value in shared)
    content_types = ''.join(f'<Override PartName="/xl/worksheets/sheet{number}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        for number in range(1, len(empty_sheets) + 2))
    sheets = ''.join(f'<sheet name="{escape(name)}" sheetId="{number}" r:id="rId{number}"/>'
        for number, name in enumerate((sheet_name, *empty_sheets), 1))
    relationships = ''.join(f'<Relationship Id="rId{number}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{number}.xml"/>'
        for number in range(1, len(empty_sheets) + 2))
    parts = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>' + content_types + '</Types>',
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": '<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>' + sheets + '</sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + relationships + f'<Relationship Id="rId{len(empty_sheets) + 2}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/></Relationships>',
        "xl/worksheets/sheet1.xml": sheet,
        "xl/sharedStrings.xml": f'<?xml version="1.0" encoding="UTF-8"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="{sum(map(len, rows))}" uniqueCount="{len(shared)}">{strings}</sst>',
    }
    empty_sheet = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData></sheetData></worksheet>')
    parts.update({f"xl/worksheets/sheet{number}.xml": empty_sheet
        for number in range(2, len(empty_sheets) + 2)})
    _zip(path, parts)


def generate_vinmec_form(out: Path | str, row_count: int = 30, seed: int = 2207) -> Path:
    """Write a deterministic workbook of conspicuously synthetic form responses."""
    if not 1 <= row_count <= 5000:
        raise ValueError("row_count must be between 1 and 5000")
    path = Path(out)
    if path.suffix.lower() != ".xlsx":
        path.mkdir(parents=True, exist_ok=True)
        path /= "GIA-he-thong-ung-tuyen-online-Vinmec.xlsx"
    else:
        path.parent.mkdir(parents=True, exist_ok=True)

    rng = random.Random(seed)
    professional_positions = ("Bác sĩ minh họa", "Điều dưỡng minh họa", "Kỹ thuật viên minh họa")
    professional_departments = ("Khoa tổng hợp giả", "Khoa ngoại giả", "Khoa xét nghiệm giả")
    support_positions = ("Chuyên viên minh họa", "Nhân viên minh họa", "Điều phối viên minh họa")
    support_departments = ("Phòng vận hành giả", "Phòng nhân sự giả", "Phòng tài chính giả")
    degrees = ("Trung cấp", "Cao đẳng", "Đại học", "Sau đại học")
    rows = [VINMEC_FORM_HEADERS]
    for index in range(row_count):
        number = index + 1
        professional = index % 2 == 0
        position_number = (index // 2) % 3
        position = (professional_positions if professional else support_positions)[position_number]
        department = (professional_departments if professional else support_departments)[position_number]
        years = round(index * 30 / max(row_count - 1, 1))
        rows.append([
            f"SYN-{number:04}", f"{1 + index % 28:02}/10/2026",
            "Đạt minh họa" if index % 3 else "", "Mời phỏng vấn minh họa" if index % 4 else "",
            f"Cơ sở minh họa {1 + index % 3}", "Chuyên môn" if professional else "Hỗ trợ",
            position if professional else "", department if professional else "",
            department if not professional else "", position, f"Ứng viên Minh họa {number:04}",
            f"SYN-{rng.randrange(100000, 999999)}", "Kinh nghiệm hoàn toàn minh họa", str(years),
            degrees[index % len(degrees)], f"ung-vien-{number:04}@example.invalid",
            f"000000{number:04}", f"Địa chỉ minh họa {number:04}", "Có" if index % 2 else "Chưa",
            "Không cung cấp", "Chuyên ngành minh họa", "Chưa", f"{1 + index % 28:02}/01/{1970 + index % 30}",
            f"000{number:009}", "Trường minh họa", "Không áp dụng" if index % 2 else "12/2027",
            f"{1 + index % 28:02}/02/2020" if index % 2 else "", "SYN-CME minh họa",
            "Bất cứ khi nào có thể nhận việc" if index % 2 else "12/15/26",
            str(10 + index % 20), str(15 + index % 20),
            ("Website", "Giới thiệu", "Mạng xã hội")[index % 3],
            "Không áp dụng", "CBNV minh họa", "Có" if index % 2 else "Không", "Toàn thời gian",
        ])
    _xlsx(path, rows, sheet_name="Hệ thống ứng tuyển online Vinme", empty_sheets=("Comments",))
    return path


def generate_form_demo(out: Path | str, seed: int = 2207) -> Path:
    """Write a recognised form workbook, typed attachments and valid demo rules."""
    root = Path(out).resolve()
    if root == REPOSITORY_ROOT or root.is_relative_to(REPOSITORY_ROOT):
        raise ValueError("Từ chối: thư mục đầu ra phải nằm ngoài repository")
    root.mkdir(parents=True, exist_ok=True)
    workbook = generate_vinmec_form(root, row_count=5, seed=seed)
    rows = [VINMEC_FORM_HEADERS]
    cases = (
        ("GIA-ĐỦ", "Điều dưỡng Giả Đủ", "Điều dưỡng", "Jan 2020 - Dec 2024", "5"),
        ("GIA-THIẾU", "Điều dưỡng Giả Thiếu", "Điều dưỡng", "Jan 2022 - Dec 2023", "2"),
        ("GIA-KHÁC", "Bác sĩ Giả Khác", "Bác sĩ", "Jan 2020 - Dec 2024", "2"),
        ("GIA-KHÔNG-ĐỌC", "Bác sĩ Giả Không Đọc", "Bác sĩ", "GIA-khoảng thời gian không đọc được", "3"),
        ("GIA-BÍ-DANH", "Y tá Giả Bí Danh", "Y tá", "Jan 2024 - Dec 2024", "1"),
    )
    for number, (tag, name, position, summary, years) in enumerate(cases, 1):
        values = {
            "Primary Column": tag, "Ngày nộp CV": "01/11/2026",
            "Vị trí ứng tuyển thuộc Khối:": "Chuyên môn",
            "(Khối Chuyên môn) Vị trí ứng tuyển:": position,
            "(Khối Chuyên môn) Khoa Anh/Chị muốn ứng tuyển": "Khoa minh họa giả",
            "Cụ thể vị trí Anh/Chị mong muốn ứng tuyển:": position,
            "Họ tên Anh/Chị:": name, "Tóm tắt về kinh nghiệm của Anh/Chị:": summary,
            "Số năm kinh nghiệm tại vị trí Anh/Chị ứng tuyển:": years,
            "Bằng cấp cao nhất:": "Đại học", "EMAIL của Anh/Chị thường sử dụng:":
                f"gia-{number}@example.invalid", "Số điện thoại Anh/Chị:": f"0000-000-{number:03d}",
            "BẢO VỆ DỮ LIỆU CÁ NHÂN": "Có",
        }
        rows.append([values.get(header, "") for header in VINMEC_FORM_HEADERS])
    _xlsx(workbook, rows, sheet_name="Hệ thống ứng tuyển online Vinme", empty_sheets=("Comments",))

    documents = (
        ("GIA-CV.pdf", "pdf"), ("GIA-bằng cấp.docx", "docx"),
        ("GIA-CCHN.pdf", "pdf"), ("GIA-sức khỏe.docx", "docx"),
        ("GIA-thư giới thiệu.pdf", "pdf"),
    )
    for number in range(1, 6):
        folder = root / f"UV-{number:05d}"
        folder.mkdir(exist_ok=True)
        selected = documents if number in {1, 3, 4, 5} else documents[:1]
        for filename, kind in selected:
            path = folder / filename
            lines = [MARKER, f"GIA hồ sơ minh họa UV-{number:05d}"]
            _pdf(path, lines) if kind == "pdf" else _docx(path, lines)
    unmatched = root / "GIA-KHONG-KHOP"
    unmatched.mkdir(exist_ok=True)
    _pdf(unmatched / "GIA-CV-khong-co-ung-vien.pdf", ["GIA không khớp ứng viên"])
    rules = {
        "blocks": {},
        "positions": {
            "Điều dưỡng": {"required": ["cv", "degree"], "optional": ["health_certificate"],
                "min_experience_years": 2, "min_education": "college", "fit_criteria": [
                    {"id": "clinical_experience", "label": "Kinh nghiệm lâm sàng phù hợp", "description": "Kinh nghiệm liên quan đến vị trí", "weight": 40},
                    {"id": "field_match", "label": "Lĩnh vực phù hợp với khoa", "description": "Lĩnh vực phù hợp với đơn vị tuyển dụng", "weight": 30},
                    {"id": "cv_consistency", "label": "CV nhất quán với biểu mẫu", "description": "Thông tin chuyên môn nhất quán", "weight": 30}]},
            "Bác sĩ": {"required": ["cv", "degree", "practising_certificate"],
                "optional": ["recommendation_letter"], "min_experience_years": 3,
                "min_education": "bachelor", "fit_criteria": [
                    {"id": "clinical_experience", "label": "Kinh nghiệm lâm sàng phù hợp", "description": "Kinh nghiệm liên quan đến vị trí", "weight": 40},
                    {"id": "specialty_match", "label": "Chuyên khoa phù hợp với khoa", "description": "Chuyên khoa phù hợp với đơn vị tuyển dụng", "weight": 30},
                    {"id": "cv_consistency", "label": "CV nhất quán với biểu mẫu", "description": "Thông tin chuyên môn nhất quán", "weight": 30}]},
        },
        "aliases": {"Y tá": "Điều dưỡng"},
    }
    (root / "completeness_rules.json").write_text(
        json.dumps(rules, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return workbook


def _docx(path: Path, lines: list[str], *, table: bool = False) -> None:
    paragraphs = "".join(f'<w:p><w:r><w:t xml:space="preserve">{escape(line)}</w:t></w:r></w:p>' for line in lines)
    if table:
        paragraphs += '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Kỹ</w:t></w:r></w:p><w:p><w:r><w:t>năng giả bị ngắt dòng</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
    document = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f'<w:body>{paragraphs}<w:sectPr/></w:body></w:document>')
    _zip(path, {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
        "word/document.xml": document,
    })


def _pdf(path: Path, lines: list[str], *, out_of_order: bool = False) -> None:
    text = [PDF_MARKER, *lines]
    if out_of_order:
        # Source order says SECOND then FIRST, while coordinates render FIRST above SECOND.
        # Separate BT/ET sections make these distinct PDF text objects, not reversed lines.
        text = [PDF_MARKER, "OUT-OF-ORDER SECOND", "OUT-OF-ORDER FIRST"]
        positions = [760, 700, 730]
        commands = [f"BT /F1 12 Tf 72 {y} Td ({line}) Tj ET"
            for line, y in zip(text, positions)]
    else:
        commands = ["BT /F1 12 Tf 72 760 Td"]
        for number, line in enumerate(text):
            safe = line.encode("ascii", "replace").decode().replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            commands.append(("0 -18 Td " if number else "") + f"({safe}) Tj")
        commands.append("ET")
    stream = "\n".join(commands).encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    output = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, obj in enumerate(objects, 1):
        offsets.append(len(output)); output.extend(f"{number} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(output)
    output.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    output.extend(b"".join(f"{offset:010} 00000 n \n".encode() for offset in offsets[1:]))
    output.extend(f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    path.write_bytes(output)


def generate(out: Path | str, seed: int = 2207) -> Path:
    """Write the synthetic dataset and return its manifest path."""
    root = Path(out).resolve()
    if root == REPOSITORY_ROOT or root.is_relative_to(REPOSITORY_ROOT):
        raise ValueError("Từ chối: thư mục đầu ra phải nằm ngoài repository")
    root.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    names = _NAMES.copy(); rng.shuffle(names)
    candidates = [{"code": f"GIA-{number:03}", "name": name,
        "email": f"ungvien-gia-{number:03}@example.invalid", "phone": f"0000-000-{number:03}"}
        for number, name in enumerate(names, 1)]
    rows = [[f"Mã ứng viên — {MARKER}", "Họ tên", "Email", "Điện thoại"]]
    rows.extend([[item["code"], item["name"], item["email"], item["phone"]] for item in candidates])
    rows.append(["", MARKER, "", ""])
    workbook = "GIA-danh-sach-ung-vien.xlsx"
    _xlsx(root / workbook, rows)

    specs = [
        (1, "GIA-CV-sach.pdf", "pdf", []), (2, "GIA-CV-sach.docx", "docx", []),
        (3, "GIA-Hồ sơ   cách lạ.pdf", "pdf", ["vietnamese_diacritics_odd_spacing_filename"]),
        (4, "GIA-cv-UNG-VIEN-GIA.docx", "docx", ["mixed_case_name"]),
        (5, "GIA-CV-Ứng-Viên-Giả-Mây-Lam.pdf", "pdf", ["duplicate_candidate_name"]),
        (5, "GIA-CV-ứng-viên-giả-mây-lam.docx", "docx", ["duplicate_candidate_name", "mixed_case_name"]),
        (6, "GIA-CV-bang-va-ngat-dong.docx", "table", ["docx_table_broken_lines"]),
        (7, "GIA-CV-thu-tu-doi.pdf", "reverse", ["pdf_out_of_order_text_objects"]),
        (8, "GIA-CV-sach-08.pdf", "pdf", []), (9, "GIA-CV-sach-09.docx", "docx", []),
        (10, "GIA-CV-sach-10.pdf", "pdf", []), (11, "GIA-CV-sach-11.docx", "docx", []),
        (11, "GIA-synthetic-corrupt.pdf", "corrupt", ["truncated_pdf"]),
    ]
    mapping = {item["code"]: [] for item in candidates}
    files = [workbook]
    variants: dict[str, list[str]] = {"candidate_without_cv": ["GIA-012"]}
    for number, filename, kind, labels in specs:
        folder = root / f"GIA-{number:03}"; folder.mkdir(exist_ok=True)
        relative = f"GIA-{number:03}/{filename}"; path = root / relative
        body = [f"Ho so cua ung vien gia GIA-{number:03}", "Khong phai nguoi that"]
        if kind in {"pdf", "reverse"}: _pdf(path, body, out_of_order=kind == "reverse")
        elif kind in {"docx", "table"}: _docx(path, [MARKER, *body], table=kind == "table")
        else: path.write_bytes(b"%PDF-1.4\n" + PDF_MARKER.encode() + b"\nTRUNCATED")
        mapping[f"GIA-{number:03}"].append(relative); files.append(relative)
        for label in labels: variants.setdefault(label, []).append(relative)
    unmatched = "GIA-KHONG-KHOP/GIA-CV-khong-co-ung-vien.pdf"
    (root / "GIA-KHONG-KHOP").mkdir(exist_ok=True)
    _pdf(root / unmatched, ["Khong co ung vien tuong ung"])
    files.append(unmatched); variants["cv_without_matching_candidate"] = [unmatched]
    manifest = {"marker": MARKER, "seed": seed, "workbook": workbook, "candidates": candidates,
        "files": files, "messy_variants": variants, "expected_candidate_to_attachments": mapping}
    manifest_path = root / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return manifest_path


class SyntheticGenerationError(ValueError):
    """A content-free error for the explicit signed generator path."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def _signed_key(data_dir: Path) -> bytes:
    key_path = data_dir / KEY_FILENAME
    try:
        descriptor = os.open(
            key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600
        )
    except FileExistsError:
        descriptor = None
    except OSError:
        raise SyntheticGenerationError("synthetic_key_unavailable") from None
    if descriptor is not None:
        key = os.urandom(32)
        try:
            os.fchmod(descriptor, 0o600)
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(key)
        except OSError:
            raise SyntheticGenerationError("synthetic_key_unavailable") from None
        return key
    descriptor = None
    try:
        descriptor = os.open(key_path, os.O_RDONLY | os.O_NOFOLLOW)
        details = os.fstat(descriptor)
        key = os.read(descriptor, 33)
    except OSError:
        raise SyntheticGenerationError("synthetic_key_unavailable") from None
    finally:
        if descriptor is not None:
            os.close(descriptor)
    if not stat.S_ISREG(details.st_mode) or details.st_mode & 0o077 or len(key) != 32:
        raise SyntheticGenerationError("synthetic_key_invalid")
    return key


def generate_signed(out: Path | str, data_dir: Path | str, seed: int = 2207) -> Path:
    """Explicitly generate and HMAC-mark synthetic PDFs/DOCXs using DATA_DIR."""
    root = Path(out).resolve()
    local_data = Path(data_dir).resolve()
    if local_data == REPOSITORY_ROOT or local_data.is_relative_to(REPOSITORY_ROOT):
        raise SyntheticGenerationError("synthetic_data_dir_refused")
    try:
        local_data.mkdir(parents=True, exist_ok=True)
    except OSError:
        raise SyntheticGenerationError("synthetic_key_unavailable") from None
    key = _signed_key(local_data)
    manifest_path = generate(root, seed)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for relative in manifest["files"]:
        path = root / relative
        if path.suffix.lower() not in {".pdf", ".docx"}:
            continue
        try:
            payload = path.read_bytes()
            signature = hmac.new(key, payload, hashlib.sha256).hexdigest().encode("ascii")
            path.write_bytes(payload + MARKER_PREFIX + signature + b"\n")
        except OSError:
            raise SyntheticGenerationError("synthetic_artifact_unavailable") from None
    return manifest_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Tạo dữ liệu ứng viên giả / synthetic")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--seed", type=int, default=2207)
    parser.add_argument("--form-demo", action="store_true")
    args = parser.parse_args(argv)
    try:
        (generate_form_demo if args.form_demo else generate)(args.out, args.seed)
    except (OSError, ValueError) as exc:
        print(f"Lỗi tạo dữ liệu giả: {exc}", file=sys.stderr)
        return 2
    print(f"Đã tạo DỮ LIỆU GIẢ / SYNTHETIC tại {args.out.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
