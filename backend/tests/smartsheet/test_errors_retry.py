import httpx
import pytest
from app.contracts import ConnectorError
from app.smartsheet.client import ReadOnlyClient, RetryPolicy


@pytest.mark.parametrize("status,code", [(401,"auth_invalid"),(403,"forbidden"),(404,"not_found")])
def test_terminal_errors_not_retried(status,code):
    seen=[]; c=ReadOnlyClient(region="us",token="x",transport=httpx.MockTransport(lambda r: seen.append(r) or httpx.Response(status)))
    with pytest.raises(ConnectorError) as caught: c.get("/sheets/1")
    assert caught.value.error.code==code and len(seen)==1


def test_retry_after_is_capped_and_invalid_json():
    sleeps=[]; calls=iter([httpx.Response(429,headers={"Retry-After":"99"}),httpx.Response(200,json={})])
    c=ReadOnlyClient(region="us",token="x",transport=httpx.MockTransport(lambda r: next(calls)),sleep=sleeps.append,
        retry=RetryPolicy(max_attempts=2,max_retry_after=1),clock=lambda:0)
    assert c.get("/sheets/1")=={} and sleeps==[1]
    bad=ReadOnlyClient(region="us",token="x",transport=httpx.MockTransport(lambda r:httpx.Response(200,text="no")))
    with pytest.raises(ConnectorError) as caught: bad.get("/sheets/1")
    assert caught.value.error.code=="invalid_response"


@pytest.mark.parametrize("handler,code", [
    (lambda r: (_ for _ in ()).throw(httpx.ReadTimeout("x")), "timeout"),
    (lambda r: (_ for _ in ()).throw(httpx.ConnectError("x")), "network"),
    (lambda r: httpx.Response(503), "server_error"),
])
def test_retry_failures_use_frozen_codes(handler, code):
        seen=[]
        def wrapped(r): seen.append(r); return handler(r)
        c=ReadOnlyClient(region="us",token="x",transport=httpx.MockTransport(wrapped),sleep=lambda _:None,
            jitter=lambda:0,clock=lambda:0,retry=RetryPolicy(max_attempts=3))
        with pytest.raises(ConnectorError) as caught:c.get("/sheets/1")
        assert caught.value.error.code == code
        assert caught.value.error.retryable and len(seen)==3


@pytest.mark.parametrize("kind", ["row", "column", "cell", "attachment"])
def test_malformed_nested_entries_map_to_invalid_response(kind):
    from .mock_api import FIXTURE, api
    def mutate(path, page, body):
        if kind == "column" and path.count("/") == 2: body["columns"] = [{}]
        if kind == "row" and path.count("/") == 2: body["rows"] = [None]; body["totalRowCount"] = 1
        if kind == "cell" and path.count("/") == 2: body["rows"][0]["cells"] = [{}]
        if kind == "attachment" and "/rows/" in path: body["data"] = [{}]; body["totalCount"] = 1
        return body
    reader, _ = api(mutate=mutate)
    if kind == "attachment":
        snapshot = reader.fetch_snapshot(FIXTURE["sheet_id"])
        assert snapshot.rows[0].attachment_listing.status.value == "failed"
        assert snapshot.rows[0].attachment_listing.error.code == "invalid_response"
        return
    with pytest.raises(ConnectorError) as caught:
        reader.fetch_snapshot(FIXTURE["sheet_id"])
    assert caught.value.error.code == "invalid_response"
