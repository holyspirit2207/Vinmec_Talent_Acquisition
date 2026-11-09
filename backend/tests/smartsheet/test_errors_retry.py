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


def test_timeout_and_5xx_are_bounded():
    for handler in (lambda r: (_ for _ in ()).throw(httpx.ReadTimeout("x")), lambda r:httpx.Response(503)):
        seen=[]
        def wrapped(r): seen.append(r); return handler(r)
        c=ReadOnlyClient(region="us",token="x",transport=httpx.MockTransport(wrapped),sleep=lambda _:None,
            jitter=lambda:0,clock=lambda:0,retry=RetryPolicy(max_attempts=3))
        with pytest.raises(ConnectorError) as caught:c.get("/sheets/1")
        assert caught.value.error.retryable and len(seen)==3
