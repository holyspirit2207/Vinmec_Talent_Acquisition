import pytest
from app.export.service import ExportOptions
from tests.export.fakes import snapshot


def test_zip_folders_only_and_low_space(service_factory):
    assert service_factory()[0].run(snapshot(1, (0,))).zip_path.exists()
    assert service_factory()[0].run(snapshot(1, (0,)), ExportOptions(folders_only=True)).zip_path is None
    service, source = service_factory(free_space=lambda _: 0)
    with pytest.raises(RuntimeError, match="Không đủ dung lượng"):
        service.run(snapshot(1, (1,)), ExportOptions(estimated_bytes=1))
    assert source.calls == [] and not service.output_dir.exists()
