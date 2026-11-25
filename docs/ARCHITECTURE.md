# Architecture

T0 is a local FastAPI boundary with no live connector, storage, export, UI, database, extraction,
OCR, or AI implementation. It binds to `127.0.0.1` by default. Later components consume the
frozen models in `backend/app/contracts.py` rather than inventing parallel representations.

The stable source identity is `sheetId -> rowId -> attachmentId`; every ID is a JSON string.
Displayed row numbers are navigation hints and never identity. Source cells retain `raw_value`
separately from `display_value`, so values such as `0012345678` survive without coercion.

## Data and privacy boundary

The bearer token stays in backend configuration, is optional at startup, and is excluded from
serialization and representation. A temporary `DownloadTicket.url` is secret, redacted from
representation and JSON, and must never be persisted, logged, or included in an error. Local data,
downloads, private fixtures, exports, spreadsheets, archives, and databases are Git-ignored.

All committed fixtures are deterministic and synthetic. No request is made to Smartsheet in T0.
US and EU are the only supported regions; unsupported regions fail configuration validation.

## Storage boundary

`app.storage.LocalStorage` is built from `Settings` and kept at `app.state.storage`.
Upload sessions, HR evaluations, completeness rules, and AI budget/audit access used by the web
application go through its typed operation-specific interfaces. Without `DATABASE_URL`, the
implementation remains the same local files; their layout, formats, permissions, locks, expiry,
and startup purge are unchanged.

When `DATABASE_URL` is configured outside demo mode, only HR evaluation entries and completeness
rules use PostgreSQL. Upload sessions, applicant rows, attachments, the evaluation identity HMAC
key, and AI budget/audit data stay local. Evaluation lookup fetches stored digests and matches them
locally, so applicant identity fields are never query parameters or database values. Database
writes are allowed only for sheets that pass the existing synthetic marker check. The two `vta_`
tables are created idempotently at startup; there is no ORM, migration, pool, local-data copy, or
fallback to local value files. Remote connections require an explicit safe TLS mode.

This phase deliberately preserves local path and open-handle signatures. A future Blob-backed
implementation must replace `UploadStorage.get_session` (session `Path`), `find_file` (open file
handle), `open_sheet` (open file handle), and `ai_sources` (sheet/CV `Path` values), together with
the current path arguments passed from those results into candidate detail and AI dossier parsing.
No generic key-value interface or storage-selection setting is introduced here.
