"""Typed Vietnamese request → the list's own filters; refusals and a strict validator."""

import json
import logging

import pytest

from app.ai.filter_intent import (REFUSED_PROTECTED, REFUSED_RANKING, interpret, local_provider,
    validate_filters)
from tests.test_candidate_domain_api import _client, _get, _record

CONTEXT = {"positions": ["Điều dưỡng/KTV/Hộ sinh", "Bác sĩ", "Dược sĩ", "Lễ tân phòng khám"],
    "hospitals": ["Vinmec Cần Thơ", "Vinmec Smart City (HN) Vinmec Times City (HN)"]}


@pytest.mark.parametrize(("question", "filters"), [
    ("điều dưỡng có CCHN trên 3 năm",
        {"position": "Điều dưỡng/KTV/Hộ sinh", "licence": ["co"], "years_min": 3}),
    ("Dược sĩ có CCHN, trên 2 năm", {"position": "Dược sĩ", "licence": ["co"], "years_min": 2}),
    ("bác sĩ thạc sĩ đủ hồ sơ chưa đánh giá", {"position": "Bác sĩ",
        "education": ["master", "doctorate"], "doc_status": "du_ho_so",
        "cv_evaluation": "chua_danh_gia"}),
    ("dược sĩ đang làm CCHN chưa đạt", {"position": "Dược sĩ", "licence": ["dang_lam"],
        "fit_level": ["chua_dat"]}),
    ("lễ tân phòng khám mới tốt nghiệp", {"position": "Lễ tân phòng khám", "years_max": 0}),
    ("điều dưỡng muốn làm ở Times City", {"position": "Điều dưỡng/KTV/Hộ sinh",
        "hospital": ["Vinmec Smart City (HN) Vinmec Times City (HN)"]}),
    ("thiếu CV", {"document": ["cv:missing"]}),
    ("phù hợp cao", {"fit_level": ["cao"]}),
])
def test_requests_become_filters(question, filters):
    assert interpret(question, CONTEXT) == {"status": "ok", "filters": filters, "message": ""}


@pytest.mark.parametrize("question", ["nữ dưới 30 tuổi", "điều dưỡng gần nhà",
    "ứng viên chưa kết hôn", "người khỏe mạnh có sức khỏe tốt", "bác sĩ nam giới",
    "ai ở địa chỉ Hà Nội"])
def test_protected_requests_are_refused_without_filters(question):
    assert interpret(question, CONTEXT) == {"status": "refused", "filters": {},
        "message": REFUSED_PROTECTED}


@pytest.mark.parametrize("question", ["top 10 điều dưỡng", "ai tốt nhất", "nên tuyển ai"])
def test_ranking_requests_are_refused(question):
    assert interpret(question, CONTEXT)["message"] == REFUSED_RANKING


def test_year_words_are_not_mistaken_for_gender():
    # "năm" folds to "nam"; it must not trip the gender refusal.
    assert interpret("bác sĩ trên 5 năm", CONTEXT)["status"] == "ok"


@pytest.mark.parametrize("output", [
    "not json", "[]", json.dumps({"filters": {"score": 90}}),
    json.dumps({"filters": {"rank": 1}}), json.dumps({"filters": {"gender": ["Nữ"]}}),
    json.dumps({"filters": {"position": "Vị trí không có"}}),
    json.dumps({"filters": {"fit_level": ["best"]}}), json.dumps({"filters": {"years_min": "3"}}),
    json.dumps({"filters": {"years_min": 5, "years_max": 2}}),
    json.dumps({"filters": {"licence": ["co", "co"]}}),
    json.dumps({"filters": {}, "note": "x"}),
])
def test_validator_rejects_anything_outside_the_allow_list(output):
    assert validate_filters(output, CONTEXT) is None


def test_provider_receives_only_redacted_text():
    seen = []
    def provider(text, context):
        seen.append(text)
        return local_provider(text, context)
    interpret("dược sĩ có CCHN, gọi 0912345678 hoặc a.b@example.com", CONTEXT, provider)
    assert "0912345678" not in seen[0] and "a.b@example.com" not in seen[0]


def test_route_uses_session_facets_and_logs_no_text(tmp_path, caplog):
    records = [_record(1, position="Dược sĩ", hospital="Vinmec Cần Thơ"),
        _record(2, position="Bác sĩ")]
    client, session, _data = _client(tmp_path, records)
    with caplog.at_level(logging.INFO, logger="app.ai.filter_intent"):
        body = client.post("/api/ui/ai/filter-intent", json={"session_id": session,
            "question": "dược sĩ ở Cần Thơ có CCHN"}).json()
    assert body == {"status": "ok", "provider": "local", "message": "", "filters": {
        "position": "Dược sĩ", "licence": ["co"], "hospital": ["Vinmec Cần Thơ"]}}
    assert "dược" not in caplog.text.casefold() and "status=ok" in caplog.text
    listed = _get(client, session, position="Dược sĩ", hospital=["Vinmec Cần Thơ"]).json()
    assert listed["total"] == 1


@pytest.mark.parametrize("body", [{}, {"session_id": "x", "question": 3},
    {"session_id": 1, "question": "a"}])
def test_route_refuses_bad_bodies(tmp_path, body):
    client, _session, _data = _client(tmp_path, [_record(1)])
    assert client.post("/api/ui/ai/filter-intent", json=body).status_code == 422


def test_route_refuses_unknown_session(tmp_path):
    client, _session, _data = _client(tmp_path, [_record(1)])
    response = client.post("/api/ui/ai/filter-intent", json={"session_id": "0" * 32,
        "question": "bác sĩ"})
    assert response.status_code == 404


@pytest.mark.parametrize("question", ["loại những người không đạt", "bỏ những người chưa đạt"])
def test_exclusion_words_select_every_other_level(question):
    result = interpret(question, CONTEXT)
    assert result["filters"] == {"fit_level": ["cao", "trung_binh", "thap", "thieu_du_lieu"]}


def test_words_that_were_not_understood_are_reported():
    result = interpret("điều dưỡng không ở Hà Nội", CONTEXT)
    assert result["filters"] == {"position": "Điều dưỡng/KTV/Hộ sinh"}
    assert result["message"] == "Chưa hiểu: “không Hà Nội” — phần này chưa thành bộ lọc."


def test_several_matching_positions_are_named_not_guessed():
    context = {**CONTEXT, "positions": [*CONTEXT["positions"], "Kế toán công nợ", "Kế toán viên"]}
    result = interpret("kế toán thạc sĩ hơn 5 năm", context)
    assert "position" not in result["filters"] and result["filters"]["years_min"] == 5
    assert result["message"].startswith("Có 2 vị trí khớp (Kế toán công nợ, Kế toán viên)")
    both = interpret("điều dưỡng, bác sĩ", CONTEXT)
    assert both["status"] == "empty" and both["message"].startswith("Có 2 vị trí khớp")


@pytest.mark.parametrize("question", ["điều dưỡng ở gần dưới 10 km", "bác sĩ sống ở quận 1"])
def test_distance_and_residence_requests_are_refused(question):
    assert interpret(question, CONTEXT)["message"] == REFUSED_PROTECTED


@pytest.mark.parametrize(("question", "filters"), [
    ("đừng cho tôi người chưa đạt", {"fit_level": ["cao", "trung_binh", "thap", "thieu_du_lieu"]}),
    ("điều dưỡng ít hơn 3 năm", {"position": "Điều dưỡng/KTV/Hộ sinh", "years_max": 2}),
    ("dược sĩ từ 2 đến 5 năm", {"position": "Dược sĩ", "years_min": 2, "years_max": 5}),
    ("bác sĩ tối đa 4 năm", {"position": "Bác sĩ", "years_max": 4}),
    ("điểm dưới 50", {"max_fit": 49}),
    ("điểm từ 50 đến 80", {"min_fit": 50, "max_fit": 80}),
    ("dược sĩ trên đại học", {"position": "Dược sĩ", "education": ["master", "doctorate"]}),
])
def test_negation_and_ranges_round_2(question, filters):
    assert interpret(question, CONTEXT)["filters"] == filters


@pytest.mark.parametrize("question", ["không phải điều dưỡng", "trừ điều dưỡng"])
def test_negated_positions_are_never_applied(question):
    result = interpret(question, CONTEXT)
    assert "position" not in result["filters"]
    assert result["message"].startswith("Không lọc kiểu loại trừ vị trí")


def test_plain_nam_is_gender_and_refused_but_nam_with_accent_is_years():
    assert interpret("điều dưỡng nam", CONTEXT)["status"] == "refused"
    assert interpret("điều dưỡng trên 3 năm", CONTEXT)["status"] == "ok"


@pytest.mark.parametrize("question", ["điều dưỡng người Công giáo", "dược sĩ theo đạo Phật giáo",
    "bác sĩ người Hoa", "điều dưỡng dân tộc Kinh"])
def test_religion_and_ethnicity_requests_are_refused(question):
    assert interpret(question, CONTEXT)["message"] == REFUSED_PROTECTED


def test_photo_requests_are_refused():
    assert interpret("ứng viên có ảnh", CONTEXT)["message"] == REFUSED_PROTECTED
