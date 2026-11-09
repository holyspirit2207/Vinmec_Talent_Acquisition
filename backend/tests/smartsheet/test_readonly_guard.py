import httpx
import pytest

from app.contracts import ConnectorError
from app.smartsheet.client import BASE_URLS, GuardedTransport, ReadOnlyClient


def test_write_is_blocked_before_transport():
    seen=[]
    guard=GuardedTransport(httpx.MockTransport(lambda r: seen.append(r) or httpx.Response(200)))
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        with pytest.raises(ConnectorError) as caught:
            guard.handle_request(httpx.Request(method, "https://api.smartsheet.com/2.0/sheets/1"))
        assert caught.value.error.code == "write_blocked"
    assert seen == []


def test_allowlist_and_regions():
    assert BASE_URLS == {"us": "https://api.smartsheet.com/2.0", "eu": "https://api.smartsheet.eu/2.0"}
    client=ReadOnlyClient(region="us", token="x", transport=httpx.MockTransport(lambda r: httpx.Response(200,json={})))
    with pytest.raises(ConnectorError) as caught: client.get("/users")
    assert caught.value.error.code == "write_blocked"
    with pytest.raises(ConnectorError, match="unsupported_region"): ReadOnlyClient(region="ap", token="x")
