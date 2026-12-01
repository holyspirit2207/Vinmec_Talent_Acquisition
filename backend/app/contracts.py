"""Frozen shared contracts for retrieval and later export work."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Annotated, Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints, field_serializer, model_validator


class FrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


AIState = Literal[
    "ok", "off", "budget_exhausted", "blocked_injection", "schema_failure", "not_wired",
    "connection_failed", "config_invalid", "synthetic_only"
]


class AIPreviewRequest(FrozenModel):
    candidate_id: str = Field(min_length=1, max_length=256)
    upload_id: str = Field(min_length=1, max_length=256)


class AIPreviewResponse(FrozenModel):
    counts: dict[str, int]
    sample: tuple[str, ...]
    text: str
    sendable: bool
    reason: str


class AIAnalyzeRequest(FrozenModel):
    candidate_id: str = Field(min_length=1, max_length=256)
    upload_id: str = Field(min_length=1, max_length=256)
    confirmed: bool


class AIAnalyzeResponse(FrozenModel):
    status: AIState
    result: dict[str, Any] | None = None


class AITestConnectionRequest(FrozenModel):
    pass


class AITestConnectionResponse(FrozenModel):
    status: AIState
    model_category: Literal["none", "injected_fake", "live"]
    latency_bucket: Literal["none", "fast"]


DocumentType = Literal["cv", "degree", "practising_certificate", "health_certificate",
    "recommendation_letter"]


FitLevel = Literal["cao", "trung_binh", "thap", "thieu_du_lieu", "chua_dat"]


class CandidateFitSummaryCriterion(FrozenModel):
    id: str
    label: str
    status: Literal["met", "partly", "not_met", "unknown", "not_applicable"]
    group: Literal["must", "docs", "bonus"] = "must"
    weight: int | None = Field(default=None, ge=1, le=100)


class CandidateFitSummary(FrozenModel):
    """Code-computed fit: `percent` is the weighted bonus score, never an AI value."""
    percent: int | None = Field(default=None, ge=0, le=100)
    met: int = Field(ge=0)
    known: int = Field(ge=0)
    unknown: int = Field(ge=0)
    level: FitLevel = "thieu_du_lieu"
    coverage: int = Field(default=0, ge=0, le=100)
    code_weight: int = Field(default=0, ge=0, le=100)
    docs_missing: bool = False
    criteria: tuple[CandidateFitSummaryCriterion, ...] = ()


class CandidateAIFit(FrozenModel):
    percent: int | None = Field(default=None, ge=0, le=100)


class CandidateActualExperience(FrozenModel):
    total_months: int | None = Field(default=None, ge=0)
    verdict: str
    periods: tuple[str, ...] = ()


class CandidateFitCriterion(CandidateFitSummaryCriterion):
    reason: str
    credit: float | None = Field(default=None, ge=0, le=1)


class CandidateFitDetail(CandidateFitSummary):
    criteria: tuple[CandidateFitCriterion, ...]


class CandidateListItem(FrozenModel):
    code: str
    name: str
    khoi: str
    position: str
    job_title: str = ""
    department: str
    years_experience: int | str | None
    actual_experience: CandidateActualExperience = CandidateActualExperience(
        verdict="Không đủ mốc thời gian")
    file_count: int = Field(ge=0)
    doc_status: str
    cv_evaluation: str
    doc_done: int = Field(ge=0)
    doc_total: int = Field(ge=0)
    needs: tuple[DocumentType, ...]
    fit: CandidateFitSummary = CandidateFitSummary(percent=None, met=0, known=0, unknown=0)
    ai_fit: CandidateAIFit = CandidateAIFit(percent=None)
    area: str = "Không xác định"
    distance_km: int | None = Field(default=None, ge=0)


class CandidateFacetValue(FrozenModel):
    value: str
    count: int = Field(ge=1)


class CandidateFacets(FrozenModel):
    position: list[str]
    doc_status: list[str]
    cv_evaluation: list[str]
    school: list[CandidateFacetValue]
    major: list[CandidateFacetValue]
    degree: list[CandidateFacetValue]
    hospital: list[CandidateFacetValue]
    channel: list[CandidateFacetValue]
    work_type: list[CandidateFacetValue]
    gender: list[CandidateFacetValue] = Field(default_factory=list, exclude_if=lambda value: not value)


class CandidateCounts(FrozenModel):
    all: int = Field(ge=0)
    du_ho_so: int = Field(ge=0)
    can_bo_sung: int = Field(ge=0)


class CandidateEvaluationCounts(FrozenModel):
    da_danh_gia: int = Field(ge=0)
    chua_danh_gia: int = Field(ge=0)


class CandidatePositionCounts(FrozenModel):
    counts: dict[str, int]
    blocks: dict[str, str] = Field(default_factory=dict)


class CandidateCriterionFacet(FrozenModel):
    id: str
    label: str
    group: Literal["must", "docs", "bonus"]
    counts: dict[str, int]


class CandidateListResponse(FrozenModel):
    items: list[CandidateListItem]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    facets: CandidateFacets
    counts: CandidateCounts
    evaluation_counts: CandidateEvaluationCounts
    level_counts: dict[str, int] = Field(default_factory=dict)
    criteria_facets: list[CandidateCriterionFacet] = Field(default_factory=list)
    rules_pending: bool = False


class CandidateDetailFile(FrozenModel):
    file_id: str
    display_name: str
    extension: str
    bucket: str
    page_count: int | None = Field(default=None, ge=1)


class CandidateChecklistFile(FrozenModel):
    file_id: str
    display_name: str


class CandidateChecklistItem(FrozenModel):
    type: DocumentType
    level: Literal["required", "optional"]
    status: Literal["present", "missing", "optional_missing"]
    files: tuple[CandidateChecklistFile, ...]


class CandidateRequirements(FrozenModel):
    min_experience_years: int | None = Field(ge=0, le=60)
    min_education: Literal["high_school", "vocational", "college", "bachelor", "master", "doctorate"] | None


class CandidateDetail(FrozenModel):
    code: str
    name: str
    khoi: str
    position: str
    job_title: str = ""
    department: str
    years_experience: int | str | None
    actual_experience: CandidateActualExperience = CandidateActualExperience(
        verdict="Không đủ mốc thời gian")
    highest_degree: str
    specialty: str
    practising_certificate: bool | None
    licence_present: bool
    licence_issue_date: str
    cme_cne: str
    availability: str
    submitted_date: str
    experience_summary: str
    previously_applied: str
    channel: str
    hospital: str = ""
    school: str = ""
    major: str = ""
    work_type: str = ""
    form_answers: dict[str, str] = Field(default_factory=dict)
    doc_status: str
    cv_evaluation: str | None
    evaluation_source: Literal["saved", "sheet"] = "sheet"
    interview_result: str | None
    files: list[CandidateDetailFile]
    checklist: tuple[CandidateChecklistItem, ...]
    requirements: CandidateRequirements
    fit: CandidateFitDetail = CandidateFitDetail(
        percent=None, met=0, known=0, unknown=0, criteria=())
    ai_fit: dict[str, Any] | None = None
    ai_result: dict[str, Any] | None = None


class ResultStatus(str, Enum):
    complete = "complete"
    partial = "partial"
    failed = "failed"


class ListingStatus(str, Enum):
    complete = "complete"
    failed = "failed"
    not_requested = "not_requested"


class AttachmentDisposition(str, Enum):
    downloaded = "downloaded"
    cached = "cached"
    external_link = "external_link"
    failed = "failed"
    skipped = "skipped"


NonEmptyString = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class ErrorInfo(FrozenModel):
    code: NonEmptyString
    message: NonEmptyString = Field(repr=False)
    http_status: int | None = Field(default=None, ge=100, le=599)
    retryable: bool = False
    context: dict[str, str] = Field(default_factory=dict, repr=False)

    @field_serializer("message", when_used="always")
    def redact_message(self, _value: str) -> str:
        return "**********"

    @field_serializer("context", when_used="always")
    def redact_context(self, value: dict[str, str]) -> dict[str, str]:
        return {"redacted": "**********"} if value else {}


class ConnectorError(Exception):
    def __init__(self, error: ErrorInfo):
        self.error = error
        super().__init__(f"{error.code}: **********")


class SourceCell(FrozenModel):
    column_id: str
    raw_value: Any = None
    display_value: str | None = None


class SourceColumn(FrozenModel):
    column_id: str
    title: str
    column_type: str
    position: int = Field(ge=0)
    primary: bool = False


class SourceAttachment(FrozenModel):
    attachment_id: str
    name: str
    attachment_type: str
    parent_type: str
    parent_id: str
    mime_type: str | None = None
    size_bytes: int | None = Field(default=None, ge=0)
    external_url: str | None = None
    version: str | None = None


class AttachmentListing(FrozenModel):
    status: ListingStatus
    attachments: list[SourceAttachment] = Field(default_factory=list)
    expected_count: int | None = Field(default=None, ge=0)
    error: ErrorInfo | None = None


class SourceRow(FrozenModel):
    row_id: str
    row_number: int | None = Field(default=None, ge=1, description="Navigation hint only")
    candidate_code: str | None = None
    is_placeholder: bool
    cells: list[SourceCell]
    attachment_listing: AttachmentListing
    anomalies: list[ErrorInfo] = Field(default_factory=list)

    @model_validator(mode="after")
    def require_placeholder_attachment_anomaly(self) -> "SourceRow":
        if self.is_placeholder and self.attachment_listing.attachments:
            if not any(error.code == "placeholder_attachment" for error in self.anomalies):
                raise ValueError("attachments on a placeholder require a placeholder_attachment anomaly")
        return self


class SnapshotCoverage(FrozenModel):
    rows_expected: int = Field(ge=0)
    rows_retrieved: int = Field(ge=0)
    attachment_lists_expected: int = Field(ge=0)
    attachment_lists_complete: int = Field(ge=0)
    complete: bool = True
    issues: list[ErrorInfo] = Field(default_factory=list)


class SnapshotCounts(FrozenModel):
    candidates: int = Field(ge=0)
    placeholders: int = Field(ge=0)
    row_attachments: int = Field(ge=0)
    sheet_attachments: int = Field(ge=0)
    total_rows: int = Field(default=0, ge=0)


class ImportSnapshot(FrozenModel):
    sheet_id: str
    sheet_name: str
    source_version: str
    captured_at: datetime
    status: ResultStatus
    columns: list[SourceColumn]
    rows: list[SourceRow]
    sheet_attachments: list[SourceAttachment] = Field(default_factory=list)
    coverage: SnapshotCoverage
    counts: SnapshotCounts
    errors: list[ErrorInfo] = Field(default_factory=list)
    version_changed_during_import: bool = False


class DownloadTicket(FrozenModel):
    sheet_id: str
    attachment_id: str
    url: SecretStr = Field(repr=False)
    expires_at: datetime | None = None

    @field_serializer("url", when_used="always")
    def redact_url(self, _value: SecretStr) -> str:
        return "**********"


class ExportedAttachment(FrozenModel):
    attachment_id: str
    original_name: str
    status: ResultStatus
    relative_path: str | None = None
    external_url: str | None = None
    size_bytes: int | None = Field(default=None, ge=0)
    sha256: str | None = None
    error: ErrorInfo | None = None
    row_id: str | None = None
    parent_type: str | None = None
    parent_id: str | None = None
    attachment_type: str | None = None
    attachment_status: AttachmentDisposition | None = None

    @model_validator(mode="after")
    def require_failure_reason(self) -> "ExportedAttachment":
        if self.status != ResultStatus.complete and self.error is None:
            raise ValueError("partial or failed attachments require ErrorInfo")
        return self


class CandidateDossier(FrozenModel):
    sheet_id: str
    row_id: str
    candidate_code: str | None = None
    source_row_number: int | None = Field(default=None, ge=1)
    status: ResultStatus
    fields: list[SourceCell]
    attachments: list[ExportedAttachment]
    errors: list[ErrorInfo] = Field(default_factory=list)
    folder: str | None = None

    @model_validator(mode="after")
    def require_failure_reason(self) -> "CandidateDossier":
        if self.status != ResultStatus.complete and not self.errors:
            raise ValueError("partial or failed dossiers require ErrorInfo")
        return self


class ExportCounts(FrozenModel):
    candidates: int = Field(default=0, ge=0)
    placeholders: int = Field(default=0, ge=0)
    row_attachments: int = Field(default=0, ge=0)
    downloaded: int = Field(default=0, ge=0)
    external: int = Field(default=0, ge=0)
    failed: int = Field(default=0, ge=0)


class ExportManifest(FrozenModel):
    export_id: str
    sheet_id: str
    created_at: datetime
    status: ResultStatus
    dossiers: list[CandidateDossier]
    errors: list[ErrorInfo] = Field(default_factory=list)
    schema_version: int = 1
    sheet_name: str | None = None
    source_version: str | None = None
    sheet_attachments: list[ExportedAttachment] = Field(default_factory=list)
    counts: ExportCounts = Field(default_factory=ExportCounts)

    @model_validator(mode="after")
    def require_failure_reason(self) -> "ExportManifest":
        if self.status != ResultStatus.complete and not self.errors:
            raise ValueError("partial or failed manifests require ErrorInfo")
        return self


class SnapshotSource(Protocol):
    def fetch_snapshot(self, sheet_id: str) -> ImportSnapshot: ...


class AttachmentSource(Protocol):
    def get_download_ticket(self, sheet_id: str, attachment_id: str) -> DownloadTicket: ...
