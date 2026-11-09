# Local XLSX file source

`FileSource` lets the existing exporter read a local XLSX export and attachments without a
Smartsheet token or network access. The first worksheet column is the candidate code. Put files
under `ATTACHMENTS_DIR/<sanitized candidate code>/<files>`; sanitization follows the exporter's
existing Windows-safe naming rules.

Construct `FileSource(XLSX_PATH, ATTACHMENTS_DIR)`, call `fetch_snapshot(sheet_id)`, and pass the
same source plus `source.transport` to `ExportService`. Download tickets always use
`https://local-attachments.invalid/`, and their URL is redacted by the frozen contract.

Rows without a candidate code are placeholders and do not request attachments. IDs are stable
SHA-256 identifiers derived from synthetic source data and relative attachment names. Attachment
versions are SHA-256 content digests. The local transport serves only the snapshot's indexed files,
re-resolves paths under `ATTACHMENTS_DIR`, and does not open sockets.

Tests and committed examples must use only synthetic data created under pytest's `tmp_path`.
Do not commit real XLSX exports, attachments, candidate names, paths, logs, or generated ZIPs.
