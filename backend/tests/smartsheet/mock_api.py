from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import parse_qs

import httpx

from app.smartsheet.client import ReadOnlyClient, RetryPolicy
from app.smartsheet.reader import SmartsheetReader


FIXTURE = json.loads((Path(__file__).parents[1] / "fixtures/synthetic/baseline_sheet.json").read_text())


def api(*, page_size=100, versions=("synthetic-v1", "synthetic-v1"), mutate=None):
    requests = []
    sheet_calls = 0
    def handler(request):
        nonlocal sheet_calls
        requests.append(request)
        path = request.url.path.removeprefix("/2.0")
        query = parse_qs(request.url.query.decode())
        page = int(query.get("page", [1])[0]); size = int(query.get("pageSize", [page_size])[0])
        if "/rows/" in path and path.endswith("/attachments"):
            row_id = path.split("/")[4]
            row = next(x for x in FIXTURE["rows"] if x["row_id"] == row_id)
            data = [wire_attachment(x) for x in row["attachments"]]
            body = paged(data, page, size)
        elif path.endswith("/attachments"):
            body = paged([], page, size)
        elif "/attachments/" in path:
            body = {"id": path.rsplit("/", 1)[1], "attachmentType": "FILE", "url": "https://signed.invalid/file?secret=hidden"}
        else:
            version = versions[min(sheet_calls, len(versions)-1)]; sheet_calls += 1
            body = {"id": FIXTURE["sheet_id"], "name": FIXTURE["sheet_name"], "version": version,
                "columns": [{"id": x["id"], "title": x["title"], "type": x["type"], "index": x["position"], "primary": x["primary"]} for x in FIXTURE["columns"]]}
            body.update(paged([wire_row(x) for x in FIXTURE["rows"]], page, size, "rows", "totalRowCount"))
        if mutate: body = mutate(path, page, body)
        return httpx.Response(200, json=body)
    transport = httpx.MockTransport(handler)
    client = ReadOnlyClient(region="us", token="synthetic-token", transport=transport,
        retry=RetryPolicy(max_attempts=3), sleep=lambda _: None, jitter=lambda: 0)
    return SmartsheetReader(client, candidate_code_column_title="Primary Column", page_size=page_size), requests


def paged(items, page, size, key="data", total_key="totalCount"):
    start = (page-1)*size
    return {"pageNumber": page, "pageSize": size, "totalPages": max(1, (len(items)+size-1)//size),
            total_key: len(items), key: items[start:start+size]}


def wire_row(row):
    return {"id": row["row_id"], "rowNumber": row["row_number"],
            "cells": [{"columnId": x["column_id"], "value": x.get("raw_value"), "displayValue": x.get("display_value")} for x in row["cells"]]}


def wire_attachment(value):
    return {"id": value["id"], "name": value["name"], "attachmentType": value["type"],
            "parentType": value["parent_type"], "parentId": value["parent_id"]}
