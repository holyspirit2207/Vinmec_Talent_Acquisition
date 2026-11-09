# Candidate export

The T2 exporter consumes an already captured `ImportSnapshot`; it does not add an HTTP route or
call Smartsheet directly. Download tickets are requested immediately before each `FILE` download.
The byte client sends no Authorization header, retries bounded timeout/5xx responses (including
`Retry-After`), and refreshes expired/403/410 tickets a bounded number of times.

## Layout

Each batch creates `export_<UTC timestamp>_<unique suffix>/` containing `candidates.xlsx`,
`manifest.json`, internal resume identity evidence in `manifest.resume.json`, and
`candidates/<candidate-code-or-NO-CODE>__<rowId>/`. Candidate folders contain `dossier.json` and
files named `<attachmentId>__<sanitized original name>`. Placeholder rows have no folder. SHEET
attachments remain in `manifest.sheet_attachments`; external links are recorded but not downloaded.
By default one atomic, ZIP64-capable ZIP is created beside the folder. Folders-only mode is
available for very large batches. ZIP entries are relative POSIX paths.

## Names and cache

Names are normalized to Vietnamese NFC. Path separators, control/Windows-illegal characters,
trailing dots/spaces, and reserved device names are replaced or escaped; harmless `..` substrings
may remain after separator replacement. Extensions survive length limits, attachment IDs prevent
duplicate-name collisions, and every resolved path is checked to be inside the export root.

Downloaded bytes are cached under
`DATA_DIR/files/<sheetId>/<rowId>/<attachmentId>/<version-or-nov>/`. The sidecar records attachment
ID, version, byte count, and SHA256. A hit is reused only after re-hashing the file and matching every
field. Version changes or tampering force a new download. Writes use `.part` followed by atomic
rename; interrupted parts are discarded and never counted.

## Status and batching

`complete` means coverage is complete and every selected direct file succeeded. `partial` means
usable output exists but coverage, attachment listing, source version, or a direct file is
incomplete. `failed` means no usable selected row/package exists. External links do not downgrade
status and are counted separately. These rules match `docs/CONTRACTS.md` and apply per candidate and
to the manifest; errors retain precise codes.

Rows can be selected by row ID, inclusive date range, or year/quarter using an existing snapshot
column. Unselected rows request no ticket and download no bytes. An injectable request pacer and
clock make rate tests deterministic. A run can resume from a saved manifest and its adjacent
`manifest.resume.json` identity evidence only when sheet, row, attachment, version, expected size,
the prior exported byte count, the real file byte count, and SHA256 all match; otherwise it
downloads fresh bytes. Verified cache hits follow the same identity and hash rules. The result reports complete, partial, and failed
candidate totals. Before any export write or download, the configured space estimate is compared
with free space; refusal uses a clear Vietnamese message.

## Workbook implementation note

The frozen T2 dependency set does not include `openpyxl`, and `backend/pyproject.toml` is immutable
for this task. The workbook is therefore emitted as standards-based OOXML using only the standard
library. It includes explicit content types, workbook/worksheet relationships, shared strings,
text-typed cells, and external hyperlink relationships. Tests parse every XML part, resolve the
shared-string round trip and all hyperlinks after fresh ZIP extraction. Replacing this minimal
writer with `openpyxl` is deferred until a later task is allowed to change dependencies.
