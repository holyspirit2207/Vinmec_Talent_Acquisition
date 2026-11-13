"""Run the real app with a synthetic, socket-free Smartsheet transport."""

from pathlib import Path
import sys

import httpx
import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import Settings
from app.main import create_app
from app.upload.form_mapping import FORM_HEADERS


def fake_smartsheet(request: httpx.Request) -> httpx.Response:
    sheet_id = request.url.path.rsplit("/", 1)[-1]
    if sheet_id == "404":
        return httpx.Response(404, json={"error": "synthetic"})
    return httpx.Response(200, json={
        "name": "Synthetic recruitment preview",
        "totalRowCount": 12,
        "columns": [{"title": title} for title in FORM_HEADERS[:6]],
    })


app = create_app(
    Settings(ui_real_data_enabled=True),
    smartsheet_transport=httpx.MockTransport(fake_smartsheet),
)


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)
