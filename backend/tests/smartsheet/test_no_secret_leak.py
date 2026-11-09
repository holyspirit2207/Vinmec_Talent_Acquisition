import httpx
from .mock_api import api, FIXTURE


def test_authorization_stays_on_api_host_and_ticket_is_redacted(caplog):
    reader,requests=api(); ticket=reader.get_download_ticket(FIXTURE["sheet_id"],"a1")
    dumped=ticket.model_dump_json()
    assert "signed.invalid" not in dumped and "hidden" not in dumped
    assert all(r.url.host=="api.smartsheet.com" and r.headers["Authorization"]=="Bearer synthetic-token" for r in requests)
    assert "synthetic-token" not in caplog.text and "signed.invalid" not in caplog.text
