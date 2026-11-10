"""Generate deterministic, invented candidate data without third-party packages."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import random
import sys
from xml.sax.saxutils import escape
import zipfile

MARKER = "DỮ LIỆU GIẢ / SYNTHETIC"
PDF_MARKER = "DU LIEU GIA / SYNTHETIC"
REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
_ZIP_TIME = (2020, 1, 1, 0, 0, 0)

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


def _xlsx(path: Path, rows: list[list[str]]) -> None:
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
            column = chr(64 + column_number)
            cells.append(f'<c r="{column}{row_number}" t="s"><v>{index(value)}</v></c>')
        xml_rows.append(f'<row r="{row_number}">{"".join(cells)}</row>')
    sheet = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(xml_rows)}</sheetData></worksheet>')
    strings = "".join(f'<si><t xml:space="preserve">{escape(value)}</t></si>' for value in shared)
    _zip(path, {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>',
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": '<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Candidates" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/></Relationships>',
        "xl/worksheets/sheet1.xml": sheet,
        "xl/sharedStrings.xml": f'<?xml version="1.0" encoding="UTF-8"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="{sum(map(len, rows))}" uniqueCount="{len(shared)}">{strings}</sst>',
    })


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Tạo dữ liệu ứng viên giả / synthetic")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--seed", type=int, default=2207)
    args = parser.parse_args(argv)
    try:
        generate(args.out, args.seed)
    except (OSError, ValueError) as exc:
        print(f"Lỗi tạo dữ liệu giả: {exc}", file=sys.stderr)
        return 2
    print(f"Đã tạo DỮ LIỆU GIẢ / SYNTHETIC tại {args.out.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
