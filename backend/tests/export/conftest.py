from datetime import datetime, timezone
import httpx
import pytest

from app.export.service import ExportService
from tests.export.fakes import TicketSource


@pytest.fixture
def service_factory(tmp_path):
    made = []
    def make(*, handler=None, source=None, **kwargs):
        source = source or TicketSource()
        handler = handler or (lambda request: httpx.Response(200, content=request.url.path.encode()))
        number = len(made)
        service = ExportService(source, data_dir=tmp_path / f"data{number}", output_dir=tmp_path / f"out{number}",
            transport=httpx.MockTransport(handler), now=lambda: datetime(2026, 1, 2, tzinfo=timezone.utc), **kwargs)
        made.append((service, source)); return service, source
    return make
