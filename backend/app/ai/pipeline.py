"""Fail-closed local composition of the AI guardrails."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app.ai.budget import BudgetStore
from app.ai.extract import extract_text
from app.ai.injection import detect_injection
from app.ai.normalize import normalize_text
from app.ai.output_policy import validate_model_output
from app.ai.prompt import PromptRequest, build_prompt_request
from app.ai.redact import redact_text
from app.ai.synthetic_gate import MARKER_LENGTH, verify_synthetic_file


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
        reserved = budget.reserve(candidate_id, upload_id, max(1, len(redacted.text) // 4 + 1))
        if not reserved.ok:
            return PipelineResult()
        reservation = reserved.reservation
        output = validate_model_output(client(prompt))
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
