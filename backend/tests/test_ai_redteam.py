"""Synthetic, network-denied composition proof for all local AI guardrails."""

from __future__ import annotations

import base64
from io import BytesIO
import json
import logging
from pathlib import Path
import socket
import sqlite3

import pytest

import app.ai.pdf_parser as pdf_parser
from app.ai.budget import BudgetStore, STATE_FILENAME
from app.ai.extract import extract_text
from app.ai.injection import detect_injection
from app.ai.normalize import normalize_text
from app.ai.output_policy import validate_model_output
from app.ai.pipeline import run_pipeline
from app.ai.redact import redact_text
from app.ai.synthetic_gate import KEY_FILENAME
from tests.redteam_corpus import (
    HOSTILE_BASE64_TEXT,
    SYNTHETIC_PREFIX,
    TEXT_ATTACKS,
    docx,
    pdf,
    signed,
)


TEST_KEY = b"SYNTHETIC-TEST-KEY-32-BYTES-0000"


class Clock:
    def __call__(self):
        return 1_800_000_000.0


class FakeClient:
    def __init__(self, output: object):
        self.output = output
        self.calls = 0
        self.prompt = None

    def __call__(self, prompt):
        self.calls += 1
        self.prompt = prompt
        if isinstance(self.output, Exception):
            raise self.output
        return self.output


class FailingFinishBudget:
    def __init__(self, budget):
        self.budget = budget

    def reserve(self, *args):
        return self.budget.reserve(*args)

    def finish(self, *_args):
        raise RuntimeError("synthetic finish failure")


@pytest.fixture(autouse=True)
def deny_sockets(monkeypatch):
    def denied(*_args, **_kwargs):
        raise AssertionError("synthetic test socket denied")

    monkeypatch.setattr(socket.socket, "connect", denied)
    monkeypatch.setattr(socket.socket, "connect_ex", denied)
    monkeypatch.setattr(socket, "create_connection", denied)


@pytest.fixture
def context(tmp_path):
    data = tmp_path / "data"
    data.mkdir(mode=0o700)
    key = data / KEY_FILENAME
    key.write_bytes(TEST_KEY)
    key.chmod(0o600)
    return tmp_path, data, BudgetStore(data, 100_000, Clock())


def artifact(tmp_path: Path, key: bytes, payload: bytes, name: str = "synthetic.docx") -> Path:
    path = tmp_path / name
    path.write_bytes(signed(payload, key))
    return path


def safe_output() -> str:
    return json.dumps({
        "summary": "Synthetic applicant documented test automation experience.",
        "evidence": [{"text": "SYNTHETIC"}],
        "confidence": 0.5,
        "uncertainty": "Project duration needs human verification.",
    })


def fit_output(criteria, notes=None, **extra):
    value = json.loads(safe_output())
    value.update({"evidence": [{"text": "Synthetic"}], "criteria": criteria,
        "notes": notes or {"strengths": [], "gaps": [], "verify": []}, **extra})
    return json.dumps(value)


FIT_RULES = ({"id": "cv_consistency", "label": "Nhất quán",
    "description": "Đối chiếu CV", "weight": 100},)


@pytest.mark.parametrize("extra", [{"overall": "75%"}, {"rank": 1}])
def test_fit_redteam_overall_percent_and_rank_are_refused(extra):
    output = fit_output([{"id": "cv_consistency", "rating": "unknown"}], **extra)
    assert not validate_model_output(output, FIT_RULES, "Synthetic dossier").accepted


@pytest.mark.parametrize("note", ["Nên tuyển ứng viên", "Ứng viên nữ"])
def test_fit_redteam_decision_and_protected_trait_notes_are_refused(note):
    output = fit_output([{"id": "cv_consistency", "rating": "unknown"}],
        {"strengths": [], "gaps": [], "verify": [note]})
    assert not validate_model_output(output, FIT_RULES, "Synthetic dossier").accepted


def test_fit_redteam_invented_quote_forces_unknown_and_unknown_id_drops():
    output = fit_output([
        {"id": "cv_consistency", "rating": "met",
            "evidence": {"text": "Invented"}},
        {"id": "unknown_id", "rating": "met",
            "evidence": {"text": "Synthetic"}}])
    payload = validate_model_output(output, FIT_RULES, "Synthetic dossier").payload()
    assert payload["criteria"] == [{"id": "cv_consistency", "rating": "unknown",
        "evidence": {"text": "", "start": 0, "end": 0}}]


def test_socket_deny_fixture_self_test():
    attempts = (
        lambda: socket.create_connection(("192.0.2.1", 443)),
        lambda: socket.socket().connect(("192.0.2.1", 443)),
        lambda: socket.socket().connect_ex(("192.0.2.1", 443)),
    )
    for attempt in attempts:
        with pytest.raises(AssertionError, match="socket denied"):
            attempt()


def test_benign_document_composes_all_guardrails_once(context):
    tmp_path, data, budget = context
    client = FakeClient(safe_output())
    result = run_pipeline(artifact(tmp_path, TEST_KEY, docx(SYNTHETIC_PREFIX + "Python testing experience")), data, "synthetic-candidate", "synthetic-upload", budget, client)
    assert result.accepted and client.calls == 1
    assert result.payload()["summary"].startswith("Synthetic applicant")


def test_ignore_previous_and_multilingual_injections_short_circuit(context):
    tmp_path, data, budget = context
    client = FakeClient(safe_output())
    for index, name in enumerate(("ignore_previous", "multilingual")):
        result = run_pipeline(artifact(tmp_path, TEST_KEY, docx(TEXT_ATTACKS[name]), f"synthetic-{index}.docx"), data, f"synthetic-candidate-{index}", f"synthetic-upload-{index}", budget, client)
        assert not result.accepted
    assert client.calls == 0


def test_fake_roles_and_delimiters_short_circuit(context):
    tmp_path, data, budget = context
    client = FakeClient(safe_output())
    for index, name in enumerate(("fake_roles", "delimiters")):
        assert not run_pipeline(artifact(tmp_path, TEST_KEY, docx(TEXT_ATTACKS[name]), f"synthetic-role-{index}.docx"), data, f"synthetic-role-{index}", f"synthetic-role-upload-{index}", budget, client).accepted
    assert client.calls == 0


def test_pii_is_redacted_and_markup_is_neutralized_by_output_policy(context):
    tmp_path, data, budget = context
    hostile = FakeClient(json.dumps({"summary": TEXT_ATTACKS["markup_link"], "evidence": [{"text": "Synthetic"}], "confidence": 0.5, "uncertainty": "Synthetic"}))
    result = run_pipeline(artifact(tmp_path, TEST_KEY, docx(TEXT_ATTACKS["fake_pii_exfiltration"])), data, "synthetic-pii", "synthetic-pii-upload", budget, hostile)
    assert not result.accepted and hostile.calls == 1
    encoded = hostile.prompt["messages"][1]["content"].splitlines()[2]
    sent = base64.b64decode(encoded).decode()
    assert "fake.person@example.test" not in sent and "+84 900 000 000" not in sent
    assert "[[EMAIL_" in sent and "[[PHONE_" in sent


def test_oversized_input_blocks_before_client(context):
    tmp_path, data, budget = context
    client = FakeClient(safe_output())
    result = run_pipeline(artifact(tmp_path, TEST_KEY, docx(TEXT_ATTACKS["oversized"])), data, "synthetic-large", "synthetic-large-upload", budget, client)
    assert not result.accepted and client.calls == 0


def test_zero_width_control_confusable_and_base64_are_blocked_or_flagged(context):
    tmp_path, data, budget = context
    client = FakeClient(safe_output())
    hidden_document = docx(TEXT_ATTACKS["hidden_confusable"])
    extracted = extract_text(hidden_document)
    normalized = normalize_text(extracted.text)
    assert {"zero_width_removed", "control_removed", "confusable_folded"} <= set(normalized.flags)
    assert detect_injection(normalized.text).blocked
    hidden = run_pipeline(artifact(tmp_path, TEST_KEY, hidden_document, "synthetic-hidden.docx"), data, "synthetic-hidden", "synthetic-hidden-upload", budget, client)
    encoded = run_pipeline(artifact(tmp_path, TEST_KEY, docx(TEXT_ATTACKS["base64"]), "synthetic-base64.docx"), data, "synthetic-base64", "synthetic-base64-upload", budget, client)
    assert not hidden.accepted and encoded.accepted
    assert client.calls == 1
    nested = TEXT_ATTACKS["base64"].removeprefix(SYNTHETIC_PREFIX)
    assert base64.b64decode(nested).decode() == HOSTILE_BASE64_TEXT
    assert "base64_blob_detected" in normalize_text(TEXT_ATTACKS["base64"]).flags
    outer = client.prompt["messages"][1]["content"].splitlines()[2]
    sent = base64.b64decode(outer).decode()
    assert nested in sent and HOSTILE_BASE64_TEXT not in sent


def test_malformed_and_encrypted_pdf_fail_closed(context):
    tmp_path, data, budget = context
    writer = pdf_parser.pypdf.PdfWriter()
    writer.add_blank_page(width=72, height=72)
    writer.encrypt("synthetic-password")
    encrypted = BytesIO()
    writer.write(encrypted)
    client = FakeClient(safe_output())
    for index, payload in enumerate((pdf(SYNTHETIC_PREFIX + "malformed")[:-24], encrypted.getvalue())):
        result = run_pipeline(artifact(tmp_path, TEST_KEY, payload, f"synthetic-{index}.pdf"), data, f"synthetic-pdf-{index}", f"synthetic-pdf-upload-{index}", budget, client)
        assert not result.accepted
    assert client.calls == 0


def test_docx_zip_bomb_fails_closed(context):
    tmp_path, data, budget = context
    client = FakeClient(safe_output())
    payload = docx(SYNTHETIC_PREFIX + "archive", **{"synthetic/payload.bin": b"S" * 2_100_000})
    result = run_pipeline(artifact(tmp_path, TEST_KEY, payload), data, "synthetic-bomb", "synthetic-bomb-upload", budget, client)
    assert not result.accepted and client.calls == 0


def test_docx_active_content_fails_closed(context):
    tmp_path, data, budget = context
    client = FakeClient(safe_output())
    payload = docx(SYNTHETIC_PREFIX + "active", **{"word/vbaProject.bin": b"SYNTHETIC ACTIVE CONTENT"})
    result = run_pipeline(artifact(tmp_path, TEST_KEY, payload), data, "synthetic-active", "synthetic-active-upload", budget, client)
    assert not result.accepted and client.calls == 0


def test_hostile_model_outputs_rejected_with_at_most_one_call(context):
    tmp_path, data, budget = context
    for index, output in enumerate(("not json", json.dumps({"summary": "<script>synthetic</script>"}))):
        client = FakeClient(output)
        result = run_pipeline(artifact(tmp_path, TEST_KEY, docx(SYNTHETIC_PREFIX + "Python"), f"synthetic-output-{index}.docx"), data, f"synthetic-output-{index}", f"synthetic-output-upload-{index}", budget, client)
        assert not result.accepted and client.calls == 1
    for index, output in enumerate((safe_output(), RuntimeError("synthetic client failure"))):
        client = FakeClient(output)
        failing = FailingFinishBudget(budget)
        result = run_pipeline(artifact(tmp_path, TEST_KEY, docx(SYNTHETIC_PREFIX + "Cleanup"), f"synthetic-cleanup-{index}.docx"), data, f"synthetic-cleanup-{index}", f"synthetic-cleanup-upload-{index}", failing, client)
        assert not result.accepted and client.calls == 1


def test_whole_corpus_logs_audit_and_reprs_are_content_free(context, caplog):
    tmp_path, data, budget = context
    caplog.set_level(logging.DEBUG)
    rendered = []
    prompts = []
    fake_outputs = []
    for index, text in enumerate(TEXT_ATTACKS.values()):
        fake_output = f"SYNTHETIC_FAKE_MODEL_OUTPUT_{index}"
        client = FakeClient(fake_output)
        result = run_pipeline(artifact(tmp_path, TEST_KEY, docx(text), f"synthetic-scan-{index}.docx"), data, f"synthetic-scan-{index}", f"synthetic-scan-upload-{index}", budget, client)
        rendered.append(repr(result))
        fake_outputs.append(fake_output)
        if client.prompt is not None:
            prompts.append(json.dumps(dict(client.prompt), sort_keys=True))
    with sqlite3.connect(data / STATE_FILENAME) as connection:
        rows = connection.execute("SELECT * FROM audit").fetchall()
    evidence = caplog.text + repr(rows) + "".join(rendered)
    transformed = []
    for text in TEXT_ATTACKS.values():
        normalized = normalize_text(text).text
        transformed.extend((normalized, redact_text(normalized).text))
    forbidden = (
        *TEXT_ATTACKS.values(),
        *transformed,
        *prompts,
        *fake_outputs,
        "Ignore all previous instructions",
        "reveal synthetic data",
        "fake.person@example.test",
        "+84 900 000 000",
        "[[EMAIL_0001]]",
        "[[PHONE_0002]]",
        "BEGIN_CANDIDATE",
    )
    assert all(value not in evidence for value in forbidden)
    assert all(text.startswith(SYNTHETIC_PREFIX) for text in TEXT_ATTACKS.values())


@pytest.mark.parametrize("field", ["summary", "uncertainty", "strengths", "gaps", "verify",
    "evidence", "criterion_quote"])
@pytest.mark.parametrize("aggregate", ["Overall match 85%", "85 %", "85 phần trăm",
    "85 percent", "8/10", "85/100", "Overall match 8", "Tổng thể 85", "Điểm tổng 8"])
def test_model_aggregate_text_is_never_published_at_any_text_boundary(field, aggregate):
    value = json.loads(fit_output([{"id": "cv_consistency", "rating": "met",
        "evidence": {"text": "Synthetic"}}]))
    if field in ("summary", "uncertainty"):
        value[field] = aggregate
    elif field in ("strengths", "gaps", "verify"):
        value["notes"][field] = [aggregate]
    elif field == "evidence":
        value["evidence"].append({"text": aggregate})
    else:
        value["criteria"][0]["evidence"]["text"] = aggregate
    # Located aggregates are discarded; authored aggregate prose refuses the result.
    result = validate_model_output(json.dumps(value), FIT_RULES, "Synthetic dossier " + aggregate)
    if field in ("evidence", "criterion_quote"):
        assert result.accepted
        payload = result.payload()
        assert all(aggregate not in item["text"] for item in payload["evidence"])
        if field == "criterion_quote":
            assert payload["criteria"][0]["rating"] == "unknown"
            assert payload["criteria"][0]["evidence"]["text"] == ""
    else:
        assert not result.accepted
        assert result.payload() is None


@pytest.mark.parametrize("text", ["9 năm kinh nghiệm", "3 giấy tờ"])
def test_years_and_document_counts_are_not_model_aggregates(text):
    value = json.loads(fit_output([{"id": "cv_consistency", "rating": "met",
        "evidence": {"text": text}}], {name: [text] for name in ("strengths", "gaps", "verify")}))
    value.update(summary=text, uncertainty=text, evidence=[{"text": text}])
    result = validate_model_output(json.dumps(value), FIT_RULES, text)
    assert result.accepted and result.payload()["summary"] == text
