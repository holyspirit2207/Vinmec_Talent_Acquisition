from app.export.service import ExportOptions
from tests.export.fakes import snapshot
import json
import httpx


def test_resume_uses_verified_cache_without_ticket(service_factory):
    service, source = service_factory()
    first = service.run(snapshot(1, (1,)))
    service, cold_source = service_factory(handler=lambda request: httpx.Response(500))
    second = service.run(snapshot(1, (1,)), ExportOptions(resume_manifest=first.export_dir / "manifest.json"))
    assert cold_source.calls == []
    assert second.manifest.counts.downloaded == 1


def test_resume_rejects_path_outside_prior_export(service_factory, tmp_path):
    first_service, _ = service_factory()
    first = first_service.run(snapshot(1, (1,)))
    manifest_path = first.export_dir / "manifest.json"
    raw = json.loads(manifest_path.read_text())
    outside = tmp_path / "outside.pdf"
    outside.write_bytes(b"outside-secret")
    raw["dossiers"][0]["attachments"][0]["relative_path"] = "../../outside.pdf"
    manifest_path.write_text(json.dumps(raw))
    service, _ = service_factory(handler=lambda request: httpx.Response(500))
    resumed = service.run(snapshot(1, (1,)), ExportOptions(resume_manifest=manifest_path))
    assert resumed.manifest.dossiers[0].status.value == "failed"
    assert not any(path.read_bytes() == b"outside-secret" for path in resumed.export_dir.rglob("*.pdf"))
    raw["dossiers"][0]["attachments"][0]["relative_path"] = str(outside.resolve())
    manifest_path.write_text(json.dumps(raw))
    absolute = service_factory(handler=lambda request: httpx.Response(500))[0].run(
        snapshot(1, (1,)), ExportOptions(resume_manifest=manifest_path))
    assert absolute.manifest.dossiers[0].status.value == "failed"
    raw["dossiers"][0]["attachments"][0]["relative_path"] = "..\\outside.pdf"
    manifest_path.write_text(json.dumps(raw))
    backslash = service_factory(handler=lambda request: httpx.Response(500))[0].run(
        snapshot(1, (1,)), ExportOptions(resume_manifest=manifest_path))
    assert backslash.manifest.dossiers[0].status.value == "failed"
