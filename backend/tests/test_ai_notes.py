import json

import pytest

from app.ai.injection import InjectionDecision, InjectionResult
from app.ai.notes import MAX_NOTES, NOTES_MAX_TOKENS, build_notes_request, validate_notes
from app.ai.redact import redact_text
from app.ai.synthetic_gate import SyntheticGateResult
from app.upload.store import UploadError, UploadStore
from tests.test_ai_routes import analyze_body, api


DOSSIER = "BIỂU MẪU\nChuyên khoa Hồi sức\n\nCV\n2019-2024 Khoa Hồi sức tích cực"


def _output(notes):
    return json.dumps({"notes": notes}, ensure_ascii=False)


def _analysis_output():
    return json.dumps({
        "summary": "Synthetic skill",
        "evidence": [{"text": "BIỂU MẪU"}],
        "confidence": 0.5,
        "uncertainty": "Synthetic uncertainty",
    })


class SequenceClient:
    def __init__(self, *outputs):
        self.outputs = iter(outputs)

    def __call__(self, _request):
        return next(self.outputs)


class AnalysisAndNotesClient:
    def __call__(self, request):
        if "extract factual notes" in request["messages"][0]["content"]:
            return _output([{"category": "skill", "value": "Synthetic skill",
                "quote": "Synthetic skill"}])
        return _analysis_output()


def test_valid_notes_keep_verbatim_quotes_and_set_source():
    result = validate_notes(_output([
        {"category": "specialty", "value": "Hồi sức", "quote": "Chuyên khoa Hồi sức"},
        {"category": "workplace", "value": "Khoa Hồi sức tích cực",
            "quote": "Khoa Hồi sức tích cực"},
    ]), DOSSIER)

    assert result.accepted
    assert len(result.notes) == 2
    assert [note["source"] for note in result.notes] == ["form", "cv"]
    assert [note["quote"] for note in result.notes] == [
        "Chuyên khoa Hồi sức", "Khoa Hồi sức tích cực"]


def test_unlocatable_quote_is_dropped_and_counted():
    result = validate_notes(_output([
        {"category": "skill", "value": "ECMO", "quote": "Không có trong hồ sơ"},
    ]), DOSSIER)

    assert result.accepted
    assert result.notes == ()
    assert result.dropped == 1


def test_protected_and_unknown_category_notes_are_dropped():
    result = validate_notes(_output([
        {"category": "role", "value": "Giới tính: Nữ", "quote": "Chuyên khoa Hồi sức"},
        {"category": "availability", "value": "đang mang thai",
            "quote": "Chuyên khoa Hồi sức"},
        {"category": "hobby", "value": "Đọc sách", "quote": "Chuyên khoa Hồi sức"},
    ]), DOSSIER)

    assert result.accepted
    assert result.notes == ()
    assert result.dropped == 3

    language = validate_notes(_output([{"category": "language", "value": "English language",
        "quote": "Chuyên khoa Hồi sức"}]), DOSSIER)
    assert language.accepted and len(language.notes) == 1


def test_limits_are_enforced():
    notes = [
        {"category": "skill", "value": f"Kỹ năng {index}", "quote": "Chuyên khoa Hồi sức"}
        for index in range(61)
    ]
    notes.append({"category": "skill", "value": "x" * 201, "quote": "Chuyên khoa Hồi sức"})
    result = validate_notes(_output(notes), DOSSIER)

    assert result.accepted
    assert len(result.notes) == MAX_NOTES
    assert result.dropped == 2


def test_notes_keep_a_complete_work_history():
    quotes = [f"Mục hồ sơ {index}" for index in range(61)]
    dossier = "\n".join(quotes)
    notes = [{"category": "workplace" if index < 6 else
        "education" if index < 8 else "licence" if index == 8 else "skill",
        "value": f"Giá trị {index}",
        "quote": quote} for index, quote in enumerate(quotes)]

    complete = validate_notes(_output(notes[:45]), dossier)
    capped = validate_notes(_output(notes), dossier)

    assert len(complete.notes) == 45
    assert len(capped.notes) == MAX_NOTES == 60
    assert capped.dropped == 1


def test_notes_request_uses_its_own_limit_and_complete_history_prompt():
    request = build_notes_request(redact_text("Synthetic"),
        InjectionResult(InjectionDecision.ALLOW, (), ()),
        SyntheticGateResult(True, "synthetic_gate_allowed"),
        "SYNTHETIC_PIPELINE_NONCE_0000000")

    assert request["max_tokens"] == NOTES_MAX_TOKENS == 6_000
    prompt = request["messages"][1]["content"]
    assert "COMPLETE history" in prompt
    assert "every employer and period" in prompt


def test_ranking_or_score_output_is_refused():
    score = validate_notes(json.dumps({"notes": [], "score": 10}), DOSSIER)
    rank = validate_notes(json.dumps({"notes": [{"category": "skill", "value": "x",
        "quote": "Chuyên khoa Hồi sức", "rank": 1}]}), DOSSIER)

    assert score.accepted is False
    assert rank.accepted is False


def test_hospital_workplace_notes_are_kept():
    dossier = "CV\nBệnh viện Đa khoa Tỉnh A\nCó bệnh nền"
    result = validate_notes(_output([
        {"category": "workplace", "value": "Bệnh viện Đa khoa Tỉnh A",
            "quote": "Bệnh viện Đa khoa Tỉnh A"},
        {"category": "mismatch", "value": "có bệnh nền", "quote": "Có bệnh nền"},
    ]), dossier)

    assert result.accepted
    assert [note["value"] for note in result.notes] == ["Bệnh viện Đa khoa Tỉnh A"]
    assert result.dropped == 1


def test_notes_failure_does_not_change_analysis_result(tmp_path):
    client, _budget = api(tmp_path, fake=SequenceClient(_analysis_output(), "not-json"))
    request = analyze_body(tmp_path)

    response = client.post("/api/ui/ai/analyze", json=request).json()

    assert response["status"] == "ok"
    assert response["result"]["summary"] == "Synthetic skill"
    assert request["candidate_id"] not in UploadStore(tmp_path / "data").ai_notes(
        request["upload_id"])


def test_notes_saved_and_deleted_with_session(tmp_path):
    notes = [{"category": "skill", "value": "Synthetic skill", "quote": "Synthetic skill"}]
    client, _budget = api(tmp_path, fake=SequenceClient(_analysis_output(), _output(notes)))
    request = analyze_body(tmp_path)
    store = UploadStore(tmp_path / "data")

    assert client.post("/api/ui/ai/analyze", json=request).json()["status"] == "ok"
    saved = store.ai_notes(request["upload_id"])
    assert saved[request["candidate_id"]] == [{
        "category": "skill", "value": "Synthetic skill", "quote": "Synthetic skill",
        "source": "form",
    }]

    store.delete_session(request["upload_id"])
    with pytest.raises(UploadError, match="upload_not_found"):
        store.ai_notes(request["upload_id"])


def test_notes_use_their_own_per_applicant_allowance(tmp_path):
    client, _budget = api(tmp_path, fake=AnalysisAndNotesClient(), cap=100_000)
    request = analyze_body(tmp_path)

    for _index in range(3):
        assert client.post("/api/ui/ai/analyze", json=request).json()["status"] == "ok"
    assert client.post("/api/ui/ai/analyze", json=request).json() == {
        "status": "budget_exhausted", "result": None}

    assert request["candidate_id"] in UploadStore(tmp_path / "data").ai_notes(
        request["upload_id"])
