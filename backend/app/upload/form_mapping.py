"""Privacy boundary for rows exported by the Vinmec application form."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
import re
import unicodedata

from app.upload.address_area import distance_to_hospital
from app.upload.completeness import CLINICAL_BLOCK, block_kind


FORM_HEADERS = (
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
)

NAME = "Họ tên Anh/Chị:"
BLOCK = "Vị trí ứng tuyển thuộc Khối:"
HOSPITAL = "Bệnh viện mong muốn làm việc:"
PROFESSIONAL_POSITION = "(Khối Chuyên môn) Vị trí ứng tuyển:"
PROFESSIONAL_DEPARTMENT = "(Khối Chuyên môn) Khoa Anh/Chị muốn ứng tuyển"
SUPPORT_POSITION = "Cụ thể vị trí Anh/Chị mong muốn ứng tuyển:"
SUPPORT_DEPARTMENT = "(Khối Hỗ trợ) Phòng ban Anh/Chị muốn ứng tuyển:"
LICENCE = "Số giấy phép hành nghề:"
YEARS = "Số năm kinh nghiệm tại vị trí Anh/Chị ứng tuyển:"
DEGREE = "Bằng cấp cao nhất:"
CERTIFICATE = "Anh/Chị đã có Chứng chỉ hành nghề chưa?"
CONSENT = "BẢO VỆ DỮ LIỆU CÁ NHÂN"
CV_EVALUATION = "Đánh giá CV"
INTERVIEW_RESULT = "Kết quả phỏng vấn"
SUBMITTED_DATE = "Ngày nộp CV"
EXPERIENCE_SUMMARY = "Tóm tắt về kinh nghiệm của Anh/Chị:"
SCHOOL = "Tên trường học:"
MAJOR = "Chuyên ngành đào tạo:"
CHANNEL = "Anh/Chị biết đến tin tuyển dụng qua kênh nào?"
WORK_TYPE = "Hình thức làm việc Anh/Chị mong muốn:"
AVAILABLE_FROM = "Thời gian có thể nhận việc:"
GENDER = "Giới tính:"
ADDRESS = "Địa chỉ hiện tại:"

# These source columns are retained only in form_answers for the single-applicant profile.
SENSITIVE_HEADERS = frozenset({
    LICENCE, "EMAIL của Anh/Chị thường sử dụng:", "Số điện thoại Anh/Chị:",
    "Địa chỉ hiện tại:", "Ngày tháng năm sinh:", "Số CMT/ CCCD:",
    "Ngày cấp giấy phép hành nghề:", "Thu nhập hiện tại của Anh/Chị? (Triệu)",
    "Thu nhập mong muốn của Anh/Chị? (Triệu)", "Thông tin CBNV:",
})


def normalize_header(value: str) -> str:
    """Return the comparison form used for every incoming header."""
    return " ".join(unicodedata.normalize("NFC", value).split()).casefold()


_CANONICAL = {normalize_header(header): header for header in FORM_HEADERS}
FORM_MATCH_MIN_HEADERS = len(FORM_HEADERS) - 1
OPTIONAL_FORM_HEADERS = frozenset({"Primary Column", SUPPORT_DEPARTMENT})
REQUIRED_FORM_HEADERS = frozenset(FORM_HEADERS) - OPTIONAL_FORM_HEADERS


NO_DEPARTMENT = "Chưa chọn phòng ban"


class FormMappingError(ValueError):
    """A coded structural error which never includes row values."""

    code = "missing_required_header"

    def __init__(self, header: str):
        self.header = header
        super().__init__(header)


@dataclass(frozen=True, slots=True)
class CandidateRecord:
    candidate_code: str
    full_name: str
    hospital: str
    block: str
    position: str
    department: str
    licence_present: bool
    experience_years: int | str | None
    highest_degree: str
    practising_certificate: bool | None
    consent: bool | None
    cv_evaluation: str
    interview_result: str
    submitted_date: str
    experience_summary: str
    school: str = ""
    major: str = ""
    channel: str = ""
    work_type: str = ""
    available_from: str = ""
    gender: str = "Không rõ"
    area: str = "Không xác định"
    distance_km: int | None = None
    form_answers: dict[str, str] = field(default_factory=dict)
    # The applicant's own job title. Clinical rows: the clinical position. Support rows: the
    # free-text title, while `position` (grouping, filters, rules) is the department.
    job_title: str = ""
    # The position main (e78af95) stored, kept only so saved HR evaluations keep matching.
    # main read real "Khối Chuyên môn (…)" rows as support rows, so for them it is the
    # "Cụ thể vị trí" answer; for "Chuyên môn" / "Khối Y tế…" it is the clinical position.
    identity_position: str = ""


def recognized_headers(headers: list[str]) -> dict[str, int]:
    """Map recognised canonical headers to their input column indexes."""
    result: dict[str, int] = {}
    for index, value in enumerate(headers):
        canonical = _CANONICAL.get(normalize_header(value))
        if canonical is not None and canonical not in result:
            result[canonical] = index
    return result


def looks_like_form(headers: list[str]) -> bool:
    """Identify near-complete form exports, including one missing required header."""
    recognized = recognized_headers(headers)
    return len(REQUIRED_FORM_HEADERS - recognized.keys()) <= 1


def _fold(value: str) -> str:
    decomposed = unicodedata.normalize("NFD", value).casefold()
    unaccented = "".join(char for char in decomposed
        if unicodedata.category(char) != "Mn").replace("đ", "d")
    return " ".join(unaccented.split())


def _boolean(value: str) -> bool | None:
    normalized = normalize_header(value)
    if normalized in {"có", "đã có", "true", "yes", "1"}:
        return True
    if normalized in {"không", "chưa", "chưa có", "false", "no", "0"}:
        return False
    return None


def _certificate(value: str) -> bool | None:
    folded = _fold(value)
    credential = "cchn" in folded or "chung chi" in folded
    if credential and "da co" in folded:
        return True
    if "dang lam" in folded or (credential and "chua co" in folded):
        return False
    return _boolean(value)


def _licence_present(value: str) -> bool:
    return _fold(value) not in {"", "no", "khong", "chua", "n/a", "-"}


def _years(value: str) -> int | str | None:
    stripped = value.strip()
    if not stripped:
        return None
    if re.fullmatch(r"[0-9]+([.,]0+)?", stripped):
        return int(re.split(r"[.,]", stripped)[0])
    folded = " ".join("".join(char for char in unicodedata.normalize("NFD", stripped).casefold()
        if unicodedata.category(char) != "Mn").replace("đ", "d").split())
    if folded == "chua co kinh nghiem":
        return 0
    if folded == "duoi 1 nam":
        return "Dưới 1 năm"
    if folded == "tren 20 nam":
        return "Trên 20 năm"
    return None


def _approved_evaluation(value: str) -> str:
    normalized = unicodedata.normalize("NFC", value)
    clean = "".join(char for char in normalized
        if not unicodedata.category(char).startswith("C"))
    return unicodedata.normalize("NFC", clean.strip())[:60]


def _date(value: str) -> str:
    stripped = value.strip()
    try:
        if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", stripped):
            number = float(stripped)
            if number < 1:
                return ""
            return (date(1899, 12, 30) + timedelta(days=int(number))).isoformat()
        if re.fullmatch(r"[0-9]{2}/[0-9]{2}/[0-9]{4}", stripped):
            return datetime.strptime(stripped, "%d/%m/%Y").date().isoformat()
        us_date = re.fullmatch(
            r"(?P<date>[0-9]{2}/[0-9]{2}/(?P<year>[0-9]{2}))"
            r"(?: (?P<time>[0-9]{1,2}:[0-9]{2})(?: (?P<period>AM|PM))?)?",
            stripped, re.IGNORECASE)
        if us_date:
            suffix = " %I:%M %p" if us_date["period"] else (
                " %H:%M" if us_date["time"] else "")
            parsed = datetime.strptime(stripped, "%m/%d/%y" + suffix)
            year = int(us_date["year"])
            # Two-digit years deterministically map 00-69 to 20xx and 70-99 to 19xx.
            return parsed.replace(year=(2000 if year <= 69 else 1900) + year).date().isoformat()
        return date.fromisoformat(stripped).isoformat()
    except (OverflowError, ValueError):
        return ""


def map_form_rows(headers: list[str], rows: list[list[str]]) -> list[CandidateRecord]:
    """Return import-order candidate records with profile-only form answers."""
    columns = recognized_headers(headers)
    for required in (NAME, BLOCK):
        if required not in columns:
            raise FormMappingError(required)

    def value(row: list[str], header: str) -> str:
        index = columns.get(header)
        return row[index].strip() if index is not None and index < len(row) else ""

    def unchanged(row: list[str], header: str) -> str:
        index = columns.get(header)
        return row[index] if index is not None and index < len(row) else ""

    records = []
    for number, row in enumerate(rows, 1):
        block = value(row, BLOCK)
        professional = block_kind(block) == CLINICAL_BLOCK
        position_header = PROFESSIONAL_POSITION if professional else SUPPORT_POSITION
        department_header = PROFESSIONAL_DEPARTMENT if professional else SUPPORT_DEPARTMENT
        title = value(row, position_header)
        department = value(row, department_header)
        # Support titles are free text (thousands of spellings); departments are a fixed list.
        group = title if professional else (department or (NO_DEPARTMENT if title else ""))
        folded_block = _fold(block)
        legacy_clinical = folded_block == "chuyen mon" or folded_block.startswith("khoi y te")
        identity_position = value(row, PROFESSIONAL_POSITION if legacy_clinical else SUPPORT_POSITION)
        # The personal address exists only for this expression. The parser returns
        # an administrative label/centre; the raw value is never assigned or retained.
        area_distance = distance_to_hospital(value(row, ADDRESS), value(row, HOSPITAL))
        records.append(CandidateRecord(
            candidate_code=f"UV-{number:05d}", full_name=value(row, NAME),
            hospital=value(row, HOSPITAL), block=block, position=group,
            department=department, job_title=title, identity_position=identity_position,
            licence_present=_licence_present(value(row, LICENCE)),
            experience_years=_years(value(row, YEARS)), highest_degree=value(row, DEGREE),
            practising_certificate=_certificate(value(row, CERTIFICATE)),
            consent=_boolean(value(row, CONSENT)),
            cv_evaluation=_approved_evaluation(value(row, CV_EVALUATION)),
            interview_result=_approved_evaluation(value(row, INTERVIEW_RESULT)),
            submitted_date=_date(value(row, SUBMITTED_DATE)),
            experience_summary=unchanged(row, EXPERIENCE_SUMMARY),
            school=value(row, SCHOOL), major=value(row, MAJOR),
            channel=value(row, CHANNEL), work_type=value(row, WORK_TYPE),
            available_from=value(row, AVAILABLE_FROM),
            gender=value(row, GENDER) or "Không rõ",
            area=area_distance[0] if area_distance else "Không xác định",
            distance_km=area_distance[1] if area_distance else None,
            form_answers={header: unchanged(row, header) for header in FORM_HEADERS
                if header not in {"Primary Column", CV_EVALUATION, INTERVIEW_RESULT}},
        ))
    return records


def serialize_records(records: list[CandidateRecord]) -> list[dict]:
    return [asdict(record) for record in records]
