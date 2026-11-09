"""Deterministic, invented fixtures shared by contract tests."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "synthetic" / "baseline_sheet.json"


def baseline_sheet() -> dict:
    """Return a fresh copy so tests cannot mutate one another."""
    return deepcopy(json.loads(FIXTURE_PATH.read_text(encoding="utf-8")))


def edge_case_sheet() -> dict:
    fixture = baseline_sheet()
    fixture["edge_cases"] = {
        "duplicate_candidate_codes": ["SYN-002", "SYN-002"],
        "duplicate_names": ["Nguyễn Mẫu", "Nguyễn Mẫu"],
        "duplicate_filenames": ["certificate.pdf", "certificate.pdf"],
        "attachment_types": ["FILE", "DISCUSSION_FILE", "LINK", "SHEET_FILE"],
        "traversal_names": ["../cv.pdf", "..\\certificate.pdf", "CON.zip"],
        "long_ids": ["900719925474099312345678901234567890"],
        "leading_zero_values": ["0012345678", "000042"],
        "placeholder_attachment_anomaly": {
            "row_id": "9007199254760000",
            "attachment_id": "9007199254770000",
            "error_code": "placeholder_attachment",
        },
    }
    return fixture
