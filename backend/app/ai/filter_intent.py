"""Turn a recruiter's typed Vietnamese request into the list's own filters.

A provider maps the redacted request to JSON. Here the only provider is a deterministic local
parser (a stand-in for a model: no key exists, nothing leaves this machine). Whatever a provider
returns passes the same strict validator: allow-listed keys, enum values, facet membership.
It never produces a score, a rank, or a filter on a protected trait (AI-OUT-04).
"""

from __future__ import annotations

import json
import re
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
    "years_max", "doc_status", "cv_evaluation", "document", "hospital", "min_fit"})
# Protected traits the score and the AI must never filter on, on top of the list-chat checks.
_EXTRA_PROTECTED = re.compile(r"(?<![a-z])(nu|phu nu|dia chi|gan nha|khoang cach|que quan|"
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
    ("chuyen khoa", "master"), ("dai hoc", "bachelor"), ("cu nhan", "bachelor"),
    ("cao dang", "college"), ("trung cap", "vocational"))
_DOCUMENT_WORDS = (("cv", "cv"), ("bang cap", "degree"), ("bang tot nghiep", "degree"),
    ("chung chi hanh nghe", "practising_certificate"), ("thu gioi thieu", "recommendation_letter"))


def _text(value: str) -> str:
    return " ".join(fold(value).replace("đ", "d").split())


def _has(text: str, phrase: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", text) is not None


def local_provider(question: str, context: dict) -> str:
    """Deterministic keyword reading of a Vietnamese request; returns provider-shaped JSON."""
    text = _text(question)
    found: dict[str, object] = {}
    positions = [name for name, words in _POSITION_WORDS.items()
        if name in context.get("positions", ()) and any(_has(text, word) for word in words)]
    positions += [name for name in context.get("positions", ())
        if name not in positions and len(_text(name)) >= 4 and _has(text, _text(name))]
    if positions:
        found["position"] = positions[0]
    licence = [state for state, words in (("dang_lam", ("dang lam cchn", "dang lam chung chi")),
        ("chua", ("chua co cchn", "chua co chung chi", "khong co cchn")),
        ("khong_yeu_cau", ("khong yeu cau cchn", "khong can cchn")),
        ("co", ("co cchn", "da co cchn", "co chung chi hanh nghe", "da co chung chi")))
        if any(_has(text, word) for word in words)]
    if licence:
        found["licence"] = licence[:1]
    if (match := re.search(r"(?:tren|tu|it nhat|>=?|hon)\s*(\d{1,2})\s*nam", text)) \
            or (match := re.search(r"(\d{1,2})\s*nam\s*(?:tro len|kinh nghiem tro len)", text)):
        found["years_min"] = int(match.group(1))
    if match := re.search(r"(?:duoi|it hon|<)\s*(\d{1,2})\s*nam", text):
        found["years_max"] = max(int(match.group(1)) - 1, 0)
    if _has(text, "chua co kinh nghiem") or _has(text, "khong co kinh nghiem") \
            or _has(text, "moi tot nghiep"):
        found["years_max"] = 0
    levels = [level for words, level in _LEVEL_WORDS if _has(text, words)]
    if not levels and (_has(text, "phu hop") and not _has(text, "khong phu hop")):
        levels = ["cao", "trung_binh"]
    if levels:
        found["fit_level"] = list(dict.fromkeys(levels))
    education = next((level for words, level in _EDUCATION_WORDS if _has(text, words)), None)
    if education:
        found["education"] = list(EDUCATION_LEVELS[EDUCATION_LEVELS.index(education):])
    if _has(text, "du ho so"):
        found["doc_status"] = "du_ho_so"
    elif _has(text, "thieu ho so") or _has(text, "can bo sung"):
        found["doc_status"] = "can_bo_sung"
    documents = []
    for words, kind in _DOCUMENT_WORDS:
        if _has(text, f"thieu {words}") or _has(text, f"chua nop {words}"):
            documents.append(f"{kind}:missing")
        elif _has(text, f"co {words}") or _has(text, f"da nop {words}"):
            documents.append(f"{kind}:present")
    if documents:
        found["document"] = documents
    if _has(text, "chua danh gia"):
        found["cv_evaluation"] = "chua_danh_gia"
    elif _has(text, "da danh gia"):
        found["cv_evaluation"] = "da_danh_gia"
    hospitals = [name for name in context.get("hospitals", ())
        if any(_has(text, core) for core in _hospital_core(name))]
    if hospitals:
        found["hospital"] = hospitals[:20]
    if match := re.search(r"(?:diem|phu hop)\s*(?:tu|tren|>=?)\s*(\d{1,3})", text):
        found["min_fit"] = min(int(match.group(1)), 100)
    return json.dumps({"filters": found}, ensure_ascii=False)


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
    if type(value) is not dict or set(value) != {"filters"} or type(value["filters"]) is not dict:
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
    if kind == "protected_attribute" or _EXTRA_PROTECTED.search(_text(question)):
        return {"status": "refused", "filters": {}, "message": REFUSED_PROTECTED}
    if kind:
        return {"status": "refused", "filters": {}, "message": REFUSED_RANKING}
    # Only the redacted request (no emails, phones, IDs, addresses) ever reaches a provider.
    filters = validate_filters(provider(redact_text(question).text, context), context)
    if filters is None:
        return {"status": "schema_failure", "filters": {}, "message": NOT_UNDERSTOOD}
    if not filters:
        return {"status": "empty", "filters": {}, "message": NOT_UNDERSTOOD}
    return {"status": "ok", "filters": filters, "message": ""}
