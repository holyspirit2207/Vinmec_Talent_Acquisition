#!/usr/bin/env python3
"""Optional local aggregate-only connector smoke check; never CI evidence."""
from __future__ import annotations
import argparse
import os
import sys

if os.environ.get("LIVE_SMARTSHEET_CHECK") != "1":
    print("Refusing live check: set LIVE_SMARTSHEET_CHECK=1 explicitly.", file=sys.stderr)
    raise SystemExit(2)
if not os.environ.get("SMARTSHEET_API_TOKEN"):
    print("Refusing live check: SMARTSHEET_API_TOKEN is required.", file=sys.stderr)
    raise SystemExit(2)

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
from app.config import Settings
from app.smartsheet import ReadOnlyClient, SmartsheetReader

parser=argparse.ArgumentParser(); parser.add_argument("--sheet-id",required=True); args=parser.parse_args()
settings=Settings.from_env(); client=ReadOnlyClient(region=settings.smartsheet_region,token=settings.smartsheet_api_token.get_secret_value())
snapshot=SmartsheetReader(client,candidate_code_column_title=settings.candidate_code_column_title).fetch_snapshot(args.sheet_id)
print(f"columns={len(snapshot.columns)} total_rows={snapshot.counts.total_rows} candidates={snapshot.counts.candidates} placeholders={snapshot.counts.placeholders}")
for row in snapshot.rows:
    if not row.is_placeholder: print(f"candidate_code={row.candidate_code} attachments={len(row.attachment_listing.attachments)}")
