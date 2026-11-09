# Frozen dossier contracts

The canonical Python models are in `backend/app/contracts.py`; their generated schemas are committed
under `docs/contracts/` and checked byte-independently as parsed JSON in tests.

`SnapshotSource.fetch_snapshot(sheet_id: str) -> ImportSnapshot` returns the complete source view:
all columns and rows, source version, counts, coverage, per-row attachment-listing status, and
unassigned sheet-level attachments. `AttachmentSource.get_download_ticket(sheet_id: str,
attachment_id: str) -> DownloadTicket` returns a short-lived redacted ticket or raises
`ConnectorError(ErrorInfo)`.

Placeholder rows are not candidates. Any attachment on a placeholder is an anomaly and must not
turn that row into a dossier. Failed attachment listing is distinct from an empty successful list.
Row numbers are hints; identity is always `sheetId -> rowId -> attachmentId` with string IDs.

`ExportManifest`, `CandidateDossier`, and `ExportedAttachment` use these semantics:

- `complete`: verified coverage and every direct file in scope succeeded.
- `partial`: some usable output exists, but coverage or a direct file is incomplete; precise
  `ErrorInfo` reasons are required.
- `failed`: no usable contracted result was produced; precise `ErrorInfo` reasons are required.

Raw values and display values remain separate. External, discussion, and sheet attachments stay
explicit; none is silently reassigned. Tokens and signed download URLs are never persisted.

## T0b additive amendments

The import contract additionally records version drift, optional source attachment URLs and
versions, optional HTTP status diagnostics, a `not_requested` listing state, coverage completeness
and issues, and a defaulted total-row count. Existing `SourceRow.attachment_listing` and
`ImportSnapshot.sheet_attachments` names remain unchanged. All additions are optional or defaulted.

The export contract keeps `ResultStatus` and its complete/partial/failed validation unchanged.
Attachment identity metadata and a separate `attachment_status` disposition distinguish
`downloaded`, `cached`, `external_link`, `failed`, and `skipped`. Dossiers may record a relative
folder. Manifests default to schema version 1 and may record sheet metadata, sheet attachments, and
default-zero candidate, placeholder, row-attachment, downloaded, external, and failed counts.

`Settings.candidate_code_column_title` reads `CANDIDATE_CODE_COLUMN_TITLE` and defaults to
`Primary Column`. `ErrorInfo` redaction and non-empty code/message rules remain unchanged.
