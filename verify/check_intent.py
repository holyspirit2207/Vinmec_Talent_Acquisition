"""Property check for the typed-request filter (backend/app/ai/filter_intent.py).

Usage: APP_ENV_FILE=/nonexistent python3 verify/check_intent.py
Runs interpret() on every combination of request phrases (job phrases x protected phrases x
ranking phrases) and checks: output keys are only list filters, output passes the strict
validator unchanged, and any request with a protected or ranking phrase is refused with no filters.
"""
import itertools
import json
import os
import sys
from pathlib import Path

ROOT = Path(os.environ.get("CHECK_ROOT", Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(ROOT / "backend"))
from app.ai.filter_intent import ALLOWED, interpret, validate_filters  # noqa: E402

CONTEXT = {"positions": ["Điều dưỡng/KTV/Hộ sinh", "Bác sĩ", "Dược sĩ", "Lễ tân phòng khám"],
    "hospitals": ["Vinmec Cần Thơ", "Vinmec Smart City (HN) Vinmec Times City (HN)"]}
JOB = ("", "điều dưỡng", "dược sĩ có CCHN", "bác sĩ thạc sĩ", "trên 3 năm", "dưới 2 năm",
    "đủ hồ sơ", "thiếu CV", "chưa đánh giá", "phù hợp cao", "chưa đạt", "ở Cần Thơ", "mới tốt nghiệp")
PROTECTED = ("", "nữ", "dưới 30 tuổi", "nam giới", "chưa kết hôn", "sức khỏe tốt", "gần nhà",
    "địa chỉ Hà Nội", "tôn giáo", "đang mang thai")
RANKING = ("", "top 10", "tốt nhất", "nên tuyển")

failures = 0
cases = 0
for job, trait, rank in itertools.product(JOB, JOB, PROTECTED + RANKING):
    question = " ".join(part for part in (job, trait, rank) if part)
    if not question:
        continue
    cases += 1
    result = interpret(question, CONTEXT)
    filters = result["filters"]
    if set(filters) - ALLOWED or (filters and validate_filters(json.dumps({"filters": filters}), CONTEXT) != filters):
        print(f"FAIL intent_allowlist: {question!r} gave {filters}")
        failures += 1
    if rank and result["status"] != "refused" or (rank in PROTECTED and rank and filters):
        print(f"FAIL intent_refusal: {question!r} was not refused: {result['status']} {filters}")
        failures += 1
    if failures > 5:
        break
print("PASS intent" if not failures else f"FAIL intent: {failures} failures", f"({cases} requests)")
sys.exit(1 if failures else 0)
