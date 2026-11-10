import warnings

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


def test_warning_policy_rejects_app_warning_and_allows_upstream_exceptions():
    with pytest.raises(DeprecationWarning):
        warnings.warn_explicit(
            "'asyncio.iscoroutinefunction' is deprecated and slated for removal in "
            "Python 3.16; use inspect.iscoroutinefunction() instead",
            DeprecationWarning,
            filename="app/policy_probe.py",
            lineno=1,
            module="app.policy_probe",
        )

    warnings.warn_explicit(
        "'asyncio.iscoroutinefunction' is deprecated and slated for removal in "
        "Python 3.16; use inspect.iscoroutinefunction() instead",
        DeprecationWarning,
        filename="fastapi/routing.py",
        lineno=1,
        module="fastapi.routing",
    )
    warnings.warn_explicit(
        "The anyio.abc.BlockingPortal alias is deprecated, use "
        "anyio.from_thread.BlockingPortal instead.",
        DeprecationWarning,
        filename="starlette/testclient.py",
        lineno=1,
        module="starlette.testclient",
    )


def test_testclient_startup_and_shutdown_under_warning_policy():
    with TestClient(create_app()) as client:
        assert client.get("/api/health").json() == {"status": "ok"}
