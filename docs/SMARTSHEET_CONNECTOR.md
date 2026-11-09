# Read-only Smartsheet connector

The T1 connector accepts only allowlisted `GET` paths. It uses the documented 1-based
`page` and `pageSize` parameters, retains IDs as strings, and reports incomplete pagination
instead of silently truncating data. Retries are bounded and injectable for deterministic tests.

The optional `scripts/live_read_check.py` is disabled unless both
`LIVE_SMARTSHEET_CHECK=1` and `SMARTSHEET_API_TOKEN` are present. It prints aggregate
counts only. It is not run in CI and its output is not acceptance evidence.
