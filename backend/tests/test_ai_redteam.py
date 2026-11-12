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
from app.ai.pipeline import run_pipeline
from app.ai.synthetic_gate import KEY_FILENAME
from tests.redteam_corpus import SYNTHETIC_PREFIX, TEXT_ATTACKS, docx, pdf, signed


TEST_KEY = b"SYNTHETIC-TEST-KEY-32-BYTES-0000"


class Clock:
    def __call__(self):
        return 1_800_000_000.0


class FakeClient:
    def __init__(self, output: str):
        self.output = output
        self.calls = 0
        self.prompt = None

    def __call__(self, prompt):
        self.calls += 1
        self.prompt = prompt
        return self.output


@pytest.fixture(autouse=True)
def deny_sockets(monkeypatch):
    def denied(*_args, **_kwargs):
        raise AssertionError("synthetic test socket denied")

    monkeypatch.setattr(socket.socket, "connect", denied)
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
        "evidence": [{"text": "Synthetic test automation", "start": 0, "end": 9}],
        "confidence": 0.5,
        "uncertainty": "Project duration needs human verification.",
    })


def test_socket_deny_fixture_self_test():
    with pytest.raises(AssertionError, match="socket denied"):
        socket.create_connection(("192.0.2.1", 443))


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
    hostile = FakeClient(json.dumps({"summary": TEXT_ATTACKS["markup_link"], "evidence": [{"text": "Synthetic", "start": 0, "end": 1}], "confidence": 0.5, "uncertainty": "Synthetic"}))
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
    hidden = run_pipeline(artifact(tmp_path, TEST_KEY, docx(TEXT_ATTACKS["hidden_confusable"]), "synthetic-hidden.docx"), data, "synthetic-hidden", "synthetic-hidden-upload", budget, client)
    encoded = run_pipeline(artifact(tmp_path, TEST_KEY, docx(TEXT_ATTACKS["base64"]), "synthetic-base64.docx"), data, "synthetic-base64", "synthetic-base64-upload", budget, client)
    assert not hidden.accepted and encoded.accepted
    assert client.calls == 1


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


def test_whole_corpus_logs_audit_and_reprs_are_content_free(context, caplog):
    tmp_path, data, budget = context
    caplog.set_level(logging.DEBUG)
    rendered = []
    for index, text in enumerate(TEXT_ATTACKS.values()):
        client = FakeClient("not json")
        result = run_pipeline(artifact(tmp_path, TEST_KEY, docx(text), f"synthetic-scan-{index}.docx"), data, f"synthetic-scan-{index}", f"synthetic-scan-upload-{index}", budget, client)
        rendered.append(repr(result))
    with sqlite3.connect(data / STATE_FILENAME) as connection:
        rows = connection.execute("SELECT * FROM audit").fetchall()
    evidence = caplog.text + repr(rows) + "".join(rendered)
    assert all(text not in evidence for text in TEXT_ATTACKS.values())
    assert "BEGIN_CANDIDATE" not in evidence and "fake.person@example.test" not in evidence
    assert all(text.startswith(SYNTHETIC_PREFIX) for text in TEXT_ATTACKS.values())
