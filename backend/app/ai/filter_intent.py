"""Turn a recruiter's typed Vietnamese request into the list's own filters.

A provider maps the redacted request to JSON. Here the only provider is a deterministic local
parser (a stand-in for a model: no key exists, nothing leaves this machine). Whatever a provider
returns passes the same strict validator: allow-listed keys, enum values, facet membership.
It never produces a score, a rank, or a filter on a protected trait (AI-OUT-04).
"""

from __future__ import annotations

import json
import re
import unicodedata
from typing import Callable, Final

from app.ai.list_chat import MAX_QUESTION_CHARS, check_question
from app.ai.redact import redact_text
from app.upload.completeness import EDUCATION_LEVELS, fold

Provider = Callable[[str, dict], str]
LEVELS: Final = ("cao", "trung_binh", "thap", "thieu_du_lieu", "chua_dat")
LICENCE: Final = ("co", "dang_lam", "chua", "khong_yeu_cau", "khong_ro")
DOCUMENTS: Final = ("cv", "degree", "practising_certificate", "health_certificate",
    "recommendation_letter")
ALLOWED: Final = frozenset({"position", "fit_level", "licence", "education", "years_min",
    "years_max", "doc_status", "cv_evaluation", "document", "hospital", "min_fit", "max_fit"})
_NEGATION = r"(?:loai|bo|tru|ngoai tru|khong lay|dung|khong phai|khong muon|khong can)"
# Protected traits the score and the AI must never filter on, on top of the list-chat checks.
_EXTRA_PROTECTED = re.compile(r"(?<![a-z])(nu|phu nu|dia chi|gan nha|o gan|km|khoang cach|que quan|song o|"
    r"cong giao|thien chua|phat giao|tin lanh|hoi giao|cao dai|hoa hao|theo dao|di chua|"
    r"nguoi kinh|nguoi hoa|dan toc|co anh|anh the|"
    r"anh chan dung|ngoai hinh|chieu cao|can nang|sinh nam|thai|con nho)(?![a-z])")
REFUSED_PROTECTED: Final = ("Không lọc theo tuổi, giới tính, nơi ở, sức khỏe, hôn nhân… "
    "Hãy mô tả yêu cầu công việc: vị trí, CCHN, kinh nghiệm, trình độ, hồ sơ.")
REFUSED_RANKING: Final = ("Bộ lọc không xếp hạng hay chọn người. Dùng sắp xếp “Mức phù hợp” "
    "để xem điểm do hệ thống tính.")
NOT_UNDERSTOOD: Final = ("Chưa hiểu yêu cầu. Ví dụ: “điều dưỡng có CCHN trên 3 năm”, "
    "“dược sĩ đủ hồ sơ chưa đánh giá”.")

_POSITION_WORDS = {
    "Điều dưỡng/KTV/Hộ sinh": ("dieu duong", "ktv", "ky thuat vien", "ho sinh"),
    "Bác sĩ": ("bac si", "bac sy"),
    "Dược sĩ": ("duoc si", "duoc"),
    "Trợ giúp chăm sóc/Hộ lý": ("ho ly", "tro giup cham soc"),
}
_LEVEL_WORDS = (("chua dat", "chua_dat"), ("khong dat", "chua_dat"), ("thieu du lieu", "thieu_du_lieu"),
    ("chua du du lieu", "thieu_du_lieu"), ("phu hop cao", "cao"), ("muc cao", "cao"),
    ("trung binh", "trung_binh"), ("phu hop thap", "thap"), ("muc thap", "thap"))
_EDUCATION_WORDS = (("tien si", "doctorate"), ("thac si", "master"), ("sau dai hoc", "master"),
    ("tren dai hoc", "master"),
    ("chuyen khoa", "master"), ("dai hoc", "bachelor"), ("cu nhan", "bachelor"),
    ("cao dang", "college"), ("trung cap", "vocational"))
_DOCUMENT_WORDS = (("cv", "cv"), ("bang cap", "degree"), ("bang tot nghiep", "degree"),
    ("chung chi hanh nghe", "practising_certificate"), ("thu gioi thieu", "recommendation_letter"))


def _text(value: str) -> str:
    return " ".join(fold(value).replace("đ", "d").split())


def _has(text: str, phrase: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", text) is not None


_STOPWORDS = frozenset(("co", "va", "o", "nhung", "nguoi", "ung", "vien", "cac", "la", "can", "tim",
    "loc", "cho", "toi", "voi", "nam", "tu", "tren", "duoi", "hon", "it", "nhat", "nao", "ai", "danh",
    "sach", "vi", "tri", "muon", "lam", "tai", "da", "dang", "hay", "giup", "xem", "lay", "cua", "kinh",
    "nghiem", "trinh", "do", "bang", "ho", "so", "va", "hoac", "khoa", "benh", "vien", "vinmec", "dat"))
_EXCLUDE = re.compile(r"(?<![a-z])" + _NEGATION + r"\s+(?:cho\s+(?:toi\s+)?)?(?:nhung\s+|cac\s+)?(?:nguoi\s+|ung vien\s+)?"
    r"(?:co\s+muc\s+|muc\s+)?(chua dat|khong dat|thieu du lieu|chua du du lieu|phu hop cao|trung binh|phu hop thap|"
    r"muc cao|muc thap)")


def local_provider(question: str, context: dict) -> str:
    """Deterministic keyword reading of a Vietnamese request; returns provider-shaped JSON.

    Every phrase it uses is blanked from `rest`; words left over are reported as notes, so the
    recruiter sees what was not turned into a filter instead of a silently wider list.
    """
    text = _text(question)
    rest = [text]
    notes: list[str] = []

    def has(phrase: str) -> bool:
        pattern = rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])"
        if re.search(pattern, text) is None:
            return False
        rest[0] = re.sub(pattern, " ", rest[0])
        return True

    def search(pattern: str):
        match = re.search(pattern, text)
        if match:
            rest[0] = rest[0].replace(match.group(0), " ")
        return match

    found: dict[str, object] = {}
    positions = [name for name, words in _POSITION_WORDS.items()
        if name in context.get("positions", ()) and any([has(word) for word in words])]
    for name in context.get("positions", ()):
        folded = _text(name)
        # Departments read "Phòng Kế toán - Tài chính": match on the words after "phòng / bộ phận".
        core = re.sub(r"^(phong|bo phan)\s+", "", folded)
        lead = " ".join(core.split()[:2])
        if name not in positions and len(folded) >= 4 and (has(folded) or (len(lead.split()) == 2 and has(lead))):
            positions.append(name)
    negated = [name for name in positions if any(re.search(_NEGATION + r"\s+(?:la\s+)?" + re.escape(word), text)
        for word in (*_POSITION_WORDS.get(name, ()), _text(name)))]
    if negated:
        positions = [name for name in positions if name not in negated]
        rest[0] = re.sub(r"(?<![a-z])" + _NEGATION + r"(?![a-z])", " ", rest[0])
        notes.append(f"Không lọc kiểu loại trừ vị trí ({', '.join(negated)}): hãy chọn vị trí cần xem trong ô Vị trí.")
    if len(positions) == 1:
        found["position"] = positions[0]
    elif positions:
        notes.append(f"Có {len(positions)} vị trí khớp ({', '.join(positions[:3])}"
            f"{'…' if len(positions) > 3 else ''}): mỗi lần lọc một vị trí, hãy chọn trong ô Vị trí.")
    licence = [state for state, words in (("dang_lam", ("dang lam cchn", "dang lam chung chi")),
        ("chua", ("chua co cchn", "chua co chung chi", "khong co cchn")),
        ("khong_yeu_cau", ("khong yeu cau cchn", "khong can cchn")),
        ("co", ("co cchn", "da co cchn", "co chung chi hanh nghe", "da co chung chi")))
        if any([has(word) for word in words])]
    if licence:
        found["licence"] = licence[:1]
    has("cchn")
    if match := search(r"tu\s*(\d{1,2})\s*(?:nam\s*)?(?:den|toi|-)\s*(\d{1,2})\s*nam"):
        low, high = sorted((int(match.group(1)), int(match.group(2))))
        found["years_min"], found["years_max"] = low, high
    else:
        if match := search(r"(?:duoi|it hon|<|toi da|khong qua)\s*(\d{1,2})\s*nam"):
            limit = int(match.group(1))
            found["years_max"] = limit if "toi da" in match.group(0) or "khong qua" in match.group(0) \
                else max(limit - 1, 0)
        if (match := search(r"(?<!it )(?:tren|tu|it nhat|>=?|hon)\s*(\d{1,2})\s*nam")) \
                or (match := search(r"(\d{1,2})\s*nam\s*(?:tro len|kinh nghiem tro len)")):
            found["years_min"] = int(match.group(1))
    if any([has(words) for words in ("chua co kinh nghiem", "khong co kinh nghiem", "moi tot nghiep")]):
        found["years_max"] = 0
    exclude = _EXCLUDE.search(text)
    levels = [level for words, level in _LEVEL_WORDS if has(words)]
    if not levels and has("phu hop") and not _has(text, "khong phu hop"):
        levels = ["cao", "trung_binh"]
    if exclude and levels:
        # "loại những người chưa đạt" means every other level, never the excluded one.
        rest[0] = re.sub(r"(?<![a-z])" + _NEGATION + r"(?![a-z])", " ", rest[0])
        levels = [level for level in LEVELS if level not in levels]
    if levels:
        found["fit_level"] = list(dict.fromkeys(levels))
    education = next((level for words, level in _EDUCATION_WORDS if has(words)), None)
    if education:
        found["education"] = list(EDUCATION_LEVELS[EDUCATION_LEVELS.index(education):])
    if has("du ho so"):
        found["doc_status"] = "du_ho_so"
    elif has("thieu ho so") or has("can bo sung"):
        found["doc_status"] = "can_bo_sung"
    documents = []
    for words, kind in _DOCUMENT_WORDS:
        if has(f"thieu {words}") or has(f"chua nop {words}"):
            documents.append(f"{kind}:missing")
        elif has(f"co {words}") or has(f"da nop {words}"):
            documents.append(f"{kind}:present")
    if documents:
        found["document"] = documents
    if has("chua danh gia"):
        found["cv_evaluation"] = "chua_danh_gia"
    elif has("da danh gia"):
        found["cv_evaluation"] = "da_danh_gia"
    hospitals = [name for name in context.get("hospitals", ())
        if any([has(core) for core in _hospital_core(name)])]
    if hospitals:
        found["hospital"] = hospitals[:20]
    if match := search(r"diem\s*(?:duoi|<|it hon)\s*(\d{1,3})"):
        found["max_fit"] = max(min(int(match.group(1)), 100) - 1, 0)
    if match := search(r"diem\s*tu\s*(\d{1,3})\s*(?:den|toi|-)\s*(\d{1,3})"):
        low, high = sorted((min(int(match.group(1)), 100), min(int(match.group(2)), 100)))
        found["min_fit"], found["max_fit"] = low, high
    elif match := search(r"(?:diem|phu hop)\s*(?:tu|tren|>=?)\s*(\d{1,3})"):
        found["min_fit"] = min(int(match.group(1)), 100)
    leftover = [word for word in re.findall(r"[a-z0-9]+", rest[0]) if word not in _STOPWORDS]
    if leftover:
        # Quote the recruiter's own words (with accents), not the folded matching form.
        wanted = set(leftover)
        original = [word for word in re.findall(r"\w+", question) if _text(word) in wanted]
        notes.append(f"Chưa hiểu: “{' '.join(original[:8] or leftover[:8])}” — phần này chưa thành bộ lọc.")
    return json.dumps({"filters": found, "notes": notes[:4]}, ensure_ascii=False)


def _hospital_core(name: str) -> tuple[str, ...]:
    """Place parts of a hospital label, e.g. ('can tho',) from 'Vinmec Cần Thơ'."""
    text = _text(re.sub(r"\(.*?\)", " ", name)).replace("phong kham", " ")
    sites = (site.strip(" -") for site in text.split("vinmec"))
    return tuple(site for site in sites if len(site) >= 4 and site not in ("vien duong lao",))


def validate_filters(output: str, context: dict) -> dict[str, object] | None:
    """Strictly accept only known filter keys and values; anything else rejects the whole output."""
    try:
        value = json.loads(output)
    except (TypeError, ValueError):
        return None
    if type(value) is not dict or set(value) - {"notes"} != {"filters"} or type(value["filters"]) is not dict:
        return None
    notes = value.get("notes", [])
    if type(notes) is not list or len(notes) > 4 or any(type(note) is not str or len(note) > 200
            for note in notes):
        return None
    filters = value["filters"]
    if set(filters) - ALLOWED:
        return None
    checks = {
        "position": lambda v: v in context.get("positions", ()),
        "fit_level": lambda v: _list_of(v, LEVELS),
        "licence": lambda v: _list_of(v, LICENCE),
        "education": lambda v: _list_of(v, EDUCATION_LEVELS),
        "years_min": lambda v: type(v) is int and 0 <= v <= 60,
        "years_max": lambda v: type(v) is int and 0 <= v <= 60,
        "doc_status": lambda v: v in ("du_ho_so", "can_bo_sung"),
        "cv_evaluation": lambda v: v in ("da_danh_gia", "chua_danh_gia"),
        "document": lambda v: _list_of(v, tuple(f"{kind}:{state}" for kind in DOCUMENTS
            for state in ("present", "missing"))),
        "hospital": lambda v: _list_of(v, tuple(context.get("hospitals", ()))),
        "min_fit": lambda v: type(v) is int and 0 <= v <= 100,
        "max_fit": lambda v: type(v) is int and 0 <= v <= 100,
    }
    if not all(checks[key](item) for key, item in filters.items()):
        return None
    if "years_min" in filters and "years_max" in filters and filters["years_min"] > filters["years_max"]:
        return None
    return filters


def _list_of(value: object, allowed: tuple) -> bool:
    return type(value) is list and 1 <= len(value) <= 20 and all(
        type(item) is str and item in allowed for item in value) and len(set(value)) == len(value)


def interpret(question: object, context: dict, provider: Provider = local_provider) -> dict:
    """Return {"status", "filters", "message"}; refusals carry no filters."""
    if type(question) is not str or not question.strip() or len(question) > MAX_QUESTION_CHARS:
        return {"status": "invalid", "filters": {}, "message": NOT_UNDERSTOOD}
    kind = check_question(question)
    plain_nam = re.search(r"(?<![\w])nam(?![\w])", unicodedata.normalize("NFC", question).casefold())
    if kind == "protected_attribute" or _EXTRA_PROTECTED.search(_text(question)) or plain_nam:
        return {"status": "refused", "filters": {}, "message": REFUSED_PROTECTED}
    if kind:
        return {"status": "refused", "filters": {}, "message": REFUSED_RANKING}
    # Only the redacted request (no emails, phones, IDs, addresses) ever reaches a provider.
    output = provider(redact_text(question).text, context)
    filters = validate_filters(output, context)
    if filters is None:
        return {"status": "schema_failure", "filters": {}, "message": NOT_UNDERSTOOD}
    notes = json.loads(output).get("notes", [])
    if not filters:
        return {"status": "empty", "filters": {}, "message": " ".join([*notes, NOT_UNDERSTOOD])}
    return {"status": "ok", "filters": filters, "message": " ".join(notes)}
