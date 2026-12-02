"""Time repeat candidate-list requests on invented applicants shaped like the count profile.

Usage (from backend/): APP_ENV_FILE=/nonexistent python3 ../scripts/bench_list.py PROFILE DATA_DIR [--count N]
DATA_DIR must be a throwaway folder inside this project (never /tmp): importing the app purges it.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import statistics
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from app.config import Settings  # noqa: E402
from app.demo_data.profile_mix import documents_for, rows_from_profile  # noqa: E402
from app.main import create_app  # noqa: E402
from app.upload.form_mapping import map_form_rows, serialize_records  # noqa: E402
from app.upload import store as store_module  # noqa: E402
from app.upload.store import UploadStore  # noqa: E402

# The app refuses a DATA_DIR inside the repository. The owner keeps throwaway data in the
# git-excluded .100x-input/ folder, so this benchmark (never the app) lifts that one check.
_init = UploadStore.__init__
def _init_outside_repo(self, data_dir):
    _init(self, data_dir)
    self.repo_root = Path("/nonexistent-repository-root")
store_module.UploadStore.__init__ = _init_outside_repo

QUERIES = {
    "plain": {},
    "position": {"position": "Điều dưỡng/KTV/Hộ sinh"},
    "sort_fit": {"sort": "fit_desc"},
    "filters": {"position": "Dược sĩ", "certificate": "co", "years_min": "2", "doc_status": "du_ho_so"},
    "search": {"q": "mây"},
}
EXTRA = {
    "fit_level": {"fit_level": ["cao", "trung_binh"]},
    "criterion": {"criterion": ["licence:met"]},
}


def prepare(profile_path: Path, data_dir: Path, count: int | None):
    profile = json.loads(profile_path.read_text(encoding="utf-8"))
    rows = rows_from_profile(profile, count or profile["applicants"])
    records = serialize_records(map_form_rows(rows[0], rows[1:]))
    app = create_app(Settings(data_dir=data_dir, ui_real_data_enabled=True))
    store = UploadStore(data_dir)
    session_id = store.create_session()["session_id"]
    session, meta = store.get_session(session_id, touch=False)
    meta["candidate_records"] = records
    files, number = {}, 0
    for code, names in documents_for(rows).items():
        for name in names:
            number += 1
            file_id = f"{number:032x}"
            files[file_id] = {"file_id": file_id, "kind": "attachment", "state": "ready",
                "display_name": name, "extension": ".pdf", "candidate_folder": code, "size": 9}
    meta["files"] = files
    store._write_meta(session, meta)

    async def local(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "client": ("127.0.0.1", 50000)}
        await app(scope, receive, send)
    return TestClient(local, base_url="http://127.0.0.1:8000"), session_id, len(records), number


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("profile", type=Path)
    parser.add_argument("data_dir", type=Path)
    parser.add_argument("--count", type=int)
    parser.add_argument("--repeat", type=int, default=7)
    parser.add_argument("--extra", action="store_true", help="also time the new fit filters")
    args = parser.parse_args()
    client, session_id, applicants, documents = prepare(args.profile, args.data_dir, args.count)
    print(f"applicants={applicants} documents={documents}")
    queries = {**QUERIES, **(EXTRA if args.extra else {})}
    for name, params in queries.items():
        params = {"session_id": session_id, "page_size": "25", **params}
        client.get("/api/candidates", params=params)  # warm caches, as a repeat request would be
        timings = []
        for _ in range(args.repeat):
            start = time.perf_counter()
            response = client.get("/api/candidates", params=params)
            timings.append(time.perf_counter() - start)
            assert response.status_code == 200, response.text[:200]
        print(f"{name:10s} median={statistics.median(timings):.3f}s total={response.json()['total']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
