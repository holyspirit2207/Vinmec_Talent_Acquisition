"""Fail-closed local composition of the AI guardrails."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
import re

from app.ai.budget import BudgetStore
from app.ai.extract import extract_text
from app.ai.injection import detect_injection
from app.ai.normalize import normalize_text
from app.ai.output_policy import validate_model_output
from app.ai.prompt import MAX_TOKENS, PromptRequest, build_prompt_request
from app.ai.redact import RedactedText, redact_text
from app.ai.synthetic_gate import MARKER_LENGTH, SyntheticGateResult, verify_synthetic_file
from app.filesource.xlsx import read_xlsx
from app.upload.form_mapping import normalize_header


DOSSIER_HEADERS = (
    "Bệnh viện mong muốn làm việc:", "Vị trí ứng tuyển thuộc Khối:",
    "(Khối Chuyên môn) Vị trí ứng tuyển:",
    "(Khối Chuyên môn) Khoa Anh/Chị muốn ứng tuyển",
    "(Khối Hỗ trợ) Phòng ban Anh/Chị muốn ứng tuyển:",
    "Cụ thể vị trí Anh/Chị mong muốn ứng tuyển:",
    "Tóm tắt về kinh nghiệm của Anh/Chị:",
    "Số năm kinh nghiệm tại vị trí Anh/Chị ứng tuyển:", "Bằng cấp cao nhất:",
    "Anh/Chị đã có Chứng chỉ hành nghề chưa?", "Chuyên ngành đào tạo:",
    "Anh/Chị đã từng ứng tuyển vào Vinmec chưa?", "Tên trường học:",
    "Thời gian dự kiến hoàn thiện Chứng chỉ hành nghề:",
    "CME/CNE/SPECIALIST CERTIFICATE:", "Thời gian có thể nhận việc:",
    "Hình thức làm việc Anh/Chị mong muốn:", "Ngày cấp giấy phép hành nghề:",
)
NAME_HEADER = "Họ tên Anh/Chị:"
LICENCE_HEADER = "Số giấy phép hành nghề:"


@dataclass(frozen=True, slots=True)
class PreparedDossier:
    redacted: RedactedText | None
    gate: SyntheticGateResult | None
    reason: str

    @property
    def sendable(self) -> bool:
        return self.redacted is not None and self.reason in {"", "form_only"}


def prepare_dossier(sheet: Path | None, cv: Path | None, data_dir: Path,
        candidate_id: str, *, sheet_gate: SyntheticGateResult | None = None) -> PreparedDossier:
    """Gate, rebuild, normalize and redact the same dossier used by both routes."""
    if sheet is None:
        return PreparedDossier(None, None, "synthetic_only")
    sheet_gate = sheet_gate or verify_synthetic_file(sheet, data_dir)
    if not sheet_gate.allowed:
        return PreparedDossier(None, None, "synthetic_only")
    cv_gate = verify_synthetic_file(cv, data_dir) if cv is not None else None
    if cv_gate is not None and not cv_gate.allowed:
        return PreparedDossier(None, None, "synthetic_only")
    try:
        headers, rows = read_xlsx(BytesIO(sheet.read_bytes()[:-MARKER_LENGTH]))
        match = re.fullmatch(r"UV-(\d+)", candidate_id)
        index = int(match.group(1)) - 1 if match else -1
        if index < 0 or index >= len(rows):
            return PreparedDossier(None, None, "candidate_not_found")
        row = rows[index]
        columns = {normalize_header(header): position for position, header in enumerate(headers)}

        def value(header: str) -> str:
            position = columns.get(normalize_header(header))
            return row[position].strip() if position is not None and position < len(row) else ""

        lines = ["BIỂU MẪU"]
        lines.extend(f"{header} {answer}" for header in DOSSIER_HEADERS
            if (answer := value(header)))
        licence = normalize_header(value(LICENCE_HEADER))
        lines.append("Có số giấy phép hành nghề: "
            + ("Không" if licence in {"", "no", "không"} else "Có"))
        name = value(NAME_HEADER)
        if cv is not None:
            extracted = extract_text(cv.read_bytes()[:-MARKER_LENGTH])
            lines.extend(("", "CV", extracted.text))
        else:
            lines.extend(("", "CV", "Không có CV; hồ sơ chỉ gồm biểu mẫu."))
        normalized_text = "\n".join(normalize_text(line).text for line in lines)
        if detect_injection(normalized_text).blocked:
            return PreparedDossier(None, sheet_gate, "blocked_injection")
        redacted = redact_text(normalized_text, (name,))
        if detect_injection(redacted.text).blocked:
            return PreparedDossier(None, sheet_gate, "blocked_injection")
        return PreparedDossier(redacted, sheet_gate, "form_only" if cv is None else "")
    except Exception:
        return PreparedDossier(None, sheet_gate, "schema_failure")


def run_prepared(prepared: PreparedDossier, candidate_id: str, upload_id: str,
        budget: BudgetStore, client: FakeClient, criteria: tuple[object, ...] = ()) -> PipelineResult:
    if prepared.redacted is None or prepared.gate is None:
        return PipelineResult(category=prepared.reason)
    reservation = ""
    try:
        injection = detect_injection(prepared.redacted.text)
        prompt = build_prompt_request(prepared.redacted, injection, prepared.gate,
            "SYNTHETIC_PIPELINE_NONCE_0000000", criteria)
        reserved = budget.reserve(candidate_id, upload_id,
            max(1, len(prepared.redacted.text) // 4 + 1 + MAX_TOKENS))
        if not reserved.ok:
            return PipelineResult(category="budget_exhausted")
        reservation = reserved.reservation
        output = validate_model_output(client(prompt), criteria, prepared.redacted.text)
        finished = budget.finish(reservation, upload_id, output.accepted, "fast")
        reservation = ""
        if not output.accepted or not finished.ok:
            return PipelineResult(category="schema_failure")
        return PipelineResult(True, "accepted", output.payload())
    except Exception:
        if reservation:
            try:
                budget.finish(reservation, upload_id, False)
            except Exception:
                pass
        return PipelineResult(category="schema_failure")


@dataclass(frozen=True, slots=True, repr=False)
class PipelineResult:
    accepted: bool = False
    category: str = "pipeline_refused"
    _payload: dict[str, object] | None = None

    def payload(self) -> dict[str, object] | None:
        return dict(self._payload) if self._payload is not None else None

    def __repr__(self) -> str:
        return "PipelineResult(accepted)" if self.accepted else "PipelineResult(refused)"

    __str__ = __repr__


FakeClient = Callable[[PromptRequest], str]


def run_pipeline(
    artifact: Path,
    data_dir: Path,
    candidate_id: str,
    upload_id: str,
    budget: BudgetStore,
    client: FakeClient,
) -> PipelineResult:
    """Run one signed artifact through every local boundary, calling the client once."""
    reservation = ""
    try:
        gate = verify_synthetic_file(artifact, data_dir)
        if not gate.allowed:
            return PipelineResult()
        signed = artifact.read_bytes()
        extracted = extract_text(signed[:-MARKER_LENGTH])
        if detect_injection(extracted.text).blocked:
            return PipelineResult()
        normalized = normalize_text(extracted.text)
        redacted = redact_text(normalized.text)
        injection = detect_injection(redacted.text)
        if injection.blocked:
            return PipelineResult()
        prompt = build_prompt_request(redacted, injection, gate, "SYNTHETIC_PIPELINE_NONCE_0000000")
        reserved = budget.reserve(candidate_id, upload_id,
            max(1, len(redacted.text) // 4 + 1 + MAX_TOKENS))
        if not reserved.ok:
            return PipelineResult()
        reservation = reserved.reservation
        output = validate_model_output(client(prompt), dossier_text=redacted.text)
        finished = budget.finish(reservation, upload_id, output.accepted, "fast")
        reservation = ""
        if not output.accepted or not finished.ok:
            return PipelineResult()
        return PipelineResult(True, "accepted", output.payload())
    except Exception:
        if reservation:
            try:
                budget.finish(reservation, upload_id, False)
            except Exception:
                pass
        return PipelineResult()
