"""Invent applicants that follow an owner-approved count profile (counts only, no real values).

The profile holds per-column answer counts and a few joint counts keyed by the clinical
position. Every name, school, summary and contact value here is invented.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import random

from app.demo_data.generator import VINMEC_FORM_HEADERS, _xlsx

BLOCK = "Vị trí ứng tuyển thuộc Khối:"
POSITION = "(Khối Chuyên môn) Vị trí ứng tuyển:"
SUPPORT_POSITIONS = {
    "Phòng Chăm sóc khách hàng": ("Lễ tân phòng khám", "Thu ngân", "Chuyên viên tư vấn dịch vụ"),
    "Phòng Nhân sự - Đào tạo": ("Chuyên viên tuyển dụng", "Chuyên viên đào tạo"),
    "Phòng Kế toán - Tài chính": ("Kế toán công nợ", "Kế toán viên"),
    "Phòng CNTT": ("Kỹ sư hệ thống", "Nhân viên hỗ trợ IT"),
    "Phòng ban khác": ("Nhân viên hành chính", "Nhân viên kho", "Lái xe", "Nhân viên vận hành"),
}
MAJORS = {
    "Bác sĩ": ("Y đa khoa", "Bác sĩ đa khoa", "Nhi khoa", "Nội khoa", "Răng hàm mặt"),
    "Điều dưỡng/KTV/Hộ sinh": ("Điều dưỡng", "Điều dưỡng đa khoa", "Hộ sinh", "Kỹ thuật xét nghiệm",
        "Kỹ thuật hình ảnh y học"),
    "Dược sĩ": ("Dược", "Dược học", "Dược sĩ đại học"),
    "Trợ giúp chăm sóc/Hộ lý": ("Chăm sóc sức khỏe cộng đồng", "Khác"),
    "": ("Quản trị kinh doanh", "Kế toán", "Công nghệ thông tin", "Ngôn ngữ Anh", "Marketing",
        "Tài chính ngân hàng", "Quản trị nhân lực"),
}
FAMILY = ("Mây", "Nắng", "Gió", "Sao", "Trăng", "Sương", "Đồi", "Sóng", "Cát", "Lá")
GIVEN = ("Lam", "Hồng", "Biếc", "Khuya", "Non", "Xuân", "Bạc", "Tím", "Mai", "Xanh", "Cam", "Ngọc")


def _clean(value: str) -> str:
    return "" if value == "(blank)" else "Khác (gộp)" if value == "(other, pooled)" else value


def _pick(rng: random.Random, counts: dict[str, int]) -> str:
    values, weights = zip(*counts.items())
    return rng.choices(values, weights)[0]


def _given(pairs: dict[str, int], position: str) -> dict[str, int]:
    key = position or "(blank)"
    found = {pair.split(" | ", 1)[1]: count for pair, count in pairs.items()
        if " | " in pair and pair.split(" | ", 1)[0] == key}
    return found or {"(blank)": 1}


def _summary(rng: random.Random, position: str, years: str) -> str:
    if rng.random() < 0.22:
        return ""
    role = position or "Nhân viên"
    try:
        stated = int(float(years))
    except ValueError:
        stated = 0 if "Chưa" in years else 1
    if rng.random() < 0.45 or stated == 0:
        return f"Từng làm {role.lower()} tại cơ sở giả lập, kinh nghiệm minh họa."
    span = max(1, stated + rng.choice((-2, -1, 0, 0, 0, 1)))
    end_year = 2025
    return (f"{rng.randint(1, 12):02}/{end_year - span} - {rng.randint(1, 12):02}/{end_year}: "
        f"{role} tại Bệnh viện Giả lập {rng.choice('ABCDE')}")


def rows_from_profile(profile: dict, count: int, seed: int = 2207) -> list[list[str]]:
    """Return header + `count` invented rows whose answer mix follows the profile counts."""
    rng = random.Random(seed)
    choices, pairs = profile["choices"], profile["pairs"]
    block_position = pairs[f"{BLOCK} | {POSITION}"]
    by_position = {name: pairs[f"{POSITION} | {name}"] for name in (
        "Bằng cấp cao nhất:", "Anh/Chị đã có Chứng chỉ hành nghề chưa?",
        "Số năm kinh nghiệm tại vị trí Anh/Chị ứng tuyển:")}
    rows = [list(VINMEC_FORM_HEADERS)]
    for index in range(count):
        number = index + 1
        pair = _pick(rng, {k: v for k, v in block_position.items() if " | " in k})
        block, position = (_clean(part) for part in pair.split(" | ", 1))
        clinical = bool(position)
        degree = _clean(_pick(rng, _given(by_position["Bằng cấp cao nhất:"], position)))
        licence = _clean(_pick(rng, _given(by_position["Anh/Chị đã có Chứng chỉ hành nghề chưa?"],
            position)))
        years = _clean(_pick(rng, _given(
            by_position["Số năm kinh nghiệm tại vị trí Anh/Chị ứng tuyển:"], position)))
        support_dept = _clean(_pick(rng, choices["(Khối Hỗ trợ) Phòng ban Anh/Chị muốn ứng tuyển:"]))
        dept_key = next((key for key in SUPPORT_POSITIONS if support_dept.startswith(key)),
            "Phòng ban khác")
        specific = position.split("/")[0].lower() + " (tự nhập)" if clinical else \
            rng.choice(SUPPORT_POSITIONS[dept_key])
        clinical_dept = _clean(_pick(rng, {k: v for k, v in choices[
            "(Khối Chuyên môn) Khoa Anh/Chị muốn ứng tuyển"].items() if k != "(blank)"})) \
            if clinical else ""
        name = f"Ứng Viên Giả {rng.choice(FAMILY)} {rng.choice(GIVEN)} {number:05}"
        row = {header: "" for header in VINMEC_FORM_HEADERS}
        row.update({
            "Primary Column": f"SYN-{number:05}",
            "Ngày nộp CV": f"{rng.randint(1, 12):02}/{rng.randint(1, 28):02}/25",
            "Đánh giá CV": _clean(_pick(rng, choices["Đánh giá CV"])),
            "Kết quả phỏng vấn": _clean(_pick(rng, choices["Kết quả phỏng vấn"])),
            "Bệnh viện mong muốn làm việc:": _clean(_pick(rng, choices["Bệnh viện mong muốn làm việc:"])),
            BLOCK: block, POSITION: position,
            "(Khối Chuyên môn) Khoa Anh/Chị muốn ứng tuyển": clinical_dept,
            "(Khối Hỗ trợ) Phòng ban Anh/Chị muốn ứng tuyển:": support_dept,
            "Cụ thể vị trí Anh/Chị mong muốn ứng tuyển:": specific,
            "Họ tên Anh/Chị:": name,
            "Số giấy phép hành nghề:": f"GIA-{rng.randrange(10**5, 10**6)}" if licence == "Tôi đã có CCHN" else "",
            "Tóm tắt về kinh nghiệm của Anh/Chị:": _summary(rng, specific, years),
            "Số năm kinh nghiệm tại vị trí Anh/Chị ứng tuyển:": years,
            "Bằng cấp cao nhất:": degree,
            "EMAIL của Anh/Chị thường sử dụng:": f"ung-vien-{number:05}@example.invalid",
            "Số điện thoại Anh/Chị:": f"0000{number:06}",
            "Địa chỉ hiện tại:": f"Địa chỉ minh họa {number:05}",
            "Anh/Chị đã có Chứng chỉ hành nghề chưa?": licence,
            "Giới tính:": rng.choice(("Nam", "Nữ")),
            "Chuyên ngành đào tạo:": rng.choice(MAJORS.get(position, MAJORS[""])),
            "Anh/Chị đã từng ứng tuyển vào Vinmec chưa?": rng.choice(("Chưa", "Rồi")),
            "Ngày tháng năm sinh:": f"{rng.randint(1, 28):02}/{rng.randint(1, 12):02}/{rng.randint(1970, 2003)}",
            "Số CMT/ CCCD:": f"000{number:09}",
            "Tên trường học:": f"Trường Giả lập {rng.choice('ABCDEFGH')}",
            "Thời gian có thể nhận việc:": rng.choice(("", "Bất cứ khi nào có thể nhận việc", "01/15/26")),
            "Anh/Chị biết đến tin tuyển dụng qua kênh nào?": _clean(_pick(rng,
                choices["Anh/Chị biết đến tin tuyển dụng qua kênh nào?"])),
            "BẢO VỆ DỮ LIỆU CÁ NHÂN": "Có",
            "Hình thức làm việc Anh/Chị mong muốn:": _clean(_pick(rng,
                choices["Hình thức làm việc Anh/Chị mong muốn:"])),
        })
        rows.append([row[header] for header in VINMEC_FORM_HEADERS])
    return rows


def documents_for(rows: list[list[str]], seed: int = 2207) -> dict[str, list[str]]:
    """Invented document file names per row code (UV-00001...), shaped like a real upload."""
    rng = random.Random(seed + 1)
    licence_at = VINMEC_FORM_HEADERS.index("Anh/Chị đã có Chứng chỉ hành nghề chưa?")
    result = {}
    for number, row in enumerate(rows[1:], 1):
        names = []
        if rng.random() < 0.9:
            names.append("CV.pdf")
        if rng.random() < 0.75:
            names.append("Bang cap.pdf")
        if row[licence_at] == "Tôi đã có CCHN" and rng.random() < 0.85:
            names.append("Chung chi hanh nghe.pdf")
        if rng.random() < 0.2:
            names.append("Giay kham suc khoe.pdf")
        if rng.random() < 0.05:
            names.append("Thu gioi thieu.pdf")
        result[f"UV-{number:05d}"] = names
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("out", type=Path, help="output .xlsx path")
    parser.add_argument("--count", type=int, default=None)
    args = parser.parse_args(argv)
    profile = json.loads(args.profile.read_text(encoding="utf-8"))
    rows = rows_from_profile(profile, args.count or profile["applicants"])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    _xlsx(args.out, rows, sheet_name="Hệ thống ứng tuyển online Vinme")
    print(f"wrote {len(rows) - 1} invented applicants to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
