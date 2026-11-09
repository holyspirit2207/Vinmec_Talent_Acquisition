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
