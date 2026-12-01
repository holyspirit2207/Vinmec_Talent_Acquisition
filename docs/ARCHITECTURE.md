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

Temporary upload sessions store parsed applicant records in a private, atomically replaced JSON
sidecar referenced by `meta.json`; legacy sessions with inline records remain readable. The sidecar
is opened with the same no-follow checks and 0600 permissions as other session files, contributes
to the session byte limit, and is removed with the session. A four-entry identity-keyed process
cache avoids reparsing it for each attachment update; cached records are immutable to callers. The
metadata pointer changes only after the sidecar is durable, so interrupted replacement leaves the
previous records visible.

Candidate-list requests build an ordered, request-local lookup from candidate codes and scan each
attachment once. The lookup preserves the first code for duplicate sanitized forms; explicit
attachment ownership still takes precedence and unknown explicit owners remain unmatched. Read
requests refresh temporary-session access metadata at most once per minute, while every write keeps
its immediate metadata update and unsaved sessions retain the same 60-minute idle lifetime.

The candidate list also has a bounded, process-local cache for advisory actual-experience readings.
It keys a digest of the capped free-text summary with the submission date and declared value, so
repeat list requests reuse a derived month total, verdict, and merged period labels without retaining
or exposing the source summary.
This display-only reader does not feed fit scoring, AI inputs, stored records, or document status.

When `DATABASE_URL` is configured outside demo mode, HR evaluations, completeness rules, and
verified synthetic upload and applicant records use PostgreSQL. AI budget counters, reservations,
cooldowns, and their hashed-identity audit rows also use PostgreSQL, so limits are shared across
instances and survive restarts. Existing local budget counts are not migrated. Upload files and the
evaluation identity HMAC key stay local. Saved synthetic sessions are kept until an
operator deletes them; unsaved sessions retain the local 60-minute expiry. Database writes are
allowed only after the existing synthetic marker check. The `vta_` tables are created idempotently
at startup; there is no ORM, migration, pool, Blob storage, or fallback to local saved records.
Remote connections require an explicit safe TLS mode.

One process reuses one lock-guarded PostgreSQL connection with prepared statements disabled for
transaction-pooler compatibility; connection, TCP user, and keepalive timeouts bound broken-network
waits, while each transaction reapplies statement and lock timeouts and rolls back on failure.
Saved-upload reservations remain memory-only, accepted attachments use one final write, and
applicant rows are batched. Failed upload writes reload the authoritative row before deciding
whether an attachment file is uncommitted and safe to remove; failures before commit are marked
definite so cleanup does not depend on a reconciliation query. An initial saved-session commit with
an unreadable outcome keeps a local uncertainty marker, preventing duplicate inserts until the
database can be reconciled or the session is deleted. Rules, evaluations, and saved-session
reads are cached only after successful database reads/writes; ambiguous write errors invalidate the
relevant cache. If the database has no rules row, the existing local rules file remains the read-only
fallback until a database rules save succeeds. Upload finalization and rule replacement run off the
request event loop while retaining their existing threading-lock boundaries.

AI budget reserve and finish operations each use one database transaction and a transaction-scoped
advisory lock; pipelined command batches keep each operation to at most five network round trips.
Database failures refuse the operation without a local fallback; an ambiguous reserve
commit remains consumed, while retained finished reservations make finish retries idempotent. No
database or process lock is held while an AI provider call runs.

This phase deliberately preserves local path and open-handle signatures. A future Blob-backed
implementation must replace `UploadStorage.get_session` (session `Path`), `find_file` (open file
handle), `open_sheet` (open file handle), `ai_sources` (sheet/CV `Path` values), and
`ai_batch_sources` (one request-scoped sheet/candidate snapshot), together with the current path
arguments passed from those results into candidate detail and AI dossier parsing. The rules screen
reads a bounded position-count response instead of paging candidate details. Batch preview/start
uses one early sheet check to reject an ineligible upload; every asynchronous applicant step
re-resolves the applicant's current sources and verifies the current sheet and CV with
`verify_synthetic_file` before they are sendable.
No generic key-value interface or storage-selection setting is introduced here.
