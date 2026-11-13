# Smartsheet connect and preview

The data-source dialog provides a read-only check before any later import flow. The browser sends the token and numeric sheet ID only in the JSON body of `POST /api/smartsheet/connect`, then uses the returned random handle with `POST /api/smartsheet/preview`. `POST /api/smartsheet/disconnect` removes the handle.

Tokens remain only in process memory, are never persisted, and are cleared from the password field immediately after submission. Handles expire after 15 minutes; no more than four are retained. `UI_REAL_DATA_ENABLED=1` and the explicit browser confirmation are both required. Preview output contains only the sheet name, row and column counts, and the recognized recruitment-form column count. It never contains cells, row IDs, or attachments.

The connector uses the existing exact-host, GET-only Smartsheet client with redirects and environment proxies disabled. Errors are returned as codes; the UI gives a Vietnamese fallback message directing users to Cách 1 upload.

The existing connector uses documented 1-based `page` and `pageSize` parameters, retains IDs as strings, and reports incomplete pagination instead of silently truncating data. Retries remain bounded and injectable for deterministic tests.

The optional `scripts/live_read_check.py` remains disabled unless both `LIVE_SMARTSHEET_CHECK=1` and `SMARTSHEET_API_TOKEN` are present. It is not run for this preview, in CI, or as acceptance evidence.

## Synthetic browser demo

From the repository root, run:

```sh
python3 backend/tests/smartsheet_fake_server.py
```

Open `http://127.0.0.1:8000/ui`, open the data-source dialog, enter any token and a numeric sheet ID, confirm real-data use, and choose **Kết nối**. The preview uses synthetic metadata and never calls Smartsheet. Choose **Ngắt kết nối** to clear it. Sheet ID `404` demonstrates the not-found fallback message.
