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


def test_cold_cache_resume_binds_version_size_and_hash(service_factory):
    snap = snapshot(1, (1,))
    item = snap.rows[0].attachment_listing.attachments[0].model_copy(update={"size_bytes": 3})
    row = snap.rows[0].model_copy(update={"attachment_listing": snap.rows[0].attachment_listing.model_copy(
        update={"attachments": [item]})})
    snap = snap.model_copy(update={"rows": [row, snap.rows[1]]})
    first = service_factory(handler=lambda request: httpx.Response(200, content=b"abc"))[0].run(snap)
    manifest = first.export_dir / "manifest.json"

    matching, matching_source = service_factory(handler=lambda request: httpx.Response(500))
    matching_result = matching.run(snap, ExportOptions(resume_manifest=manifest))
    assert matching_source.calls == []
    assert matching_result.manifest.dossiers[0].attachments[0].attachment_status.value == "cached"

    changed_version = item.model_copy(update={"version": "2"})
    version_row = row.model_copy(update={"attachment_listing": row.attachment_listing.model_copy(
        update={"attachments": [changed_version]})})
    version_snap = snap.model_copy(update={"rows": [version_row, snap.rows[1]]})
    version_service, version_source = service_factory(handler=lambda request: httpx.Response(200, content=b"abc"))
    version_result = version_service.run(version_snap, ExportOptions(resume_manifest=manifest))
    assert len(version_source.calls) == 1
    assert version_result.manifest.dossiers[0].attachments[0].attachment_status.value == "downloaded"

    changed_size = item.model_copy(update={"size_bytes": 4})
    size_row = row.model_copy(update={"attachment_listing": row.attachment_listing.model_copy(
        update={"attachments": [changed_size]})})
    size_snap = snap.model_copy(update={"rows": [size_row, snap.rows[1]]})
    size_service, size_source = service_factory(handler=lambda request: httpx.Response(200, content=b"abcd"))
    size_result = size_service.run(size_snap, ExportOptions(resume_manifest=manifest))
    assert len(size_source.calls) == 1
    assert size_result.manifest.dossiers[0].attachments[0].attachment_status.value == "downloaded"


def test_cold_cache_resume_rejects_other_sheet_with_colliding_ids(service_factory):
    prior = snapshot(1, (1,))
    prior_item = prior.rows[0].attachment_listing.attachments[0].model_copy(update={"size_bytes": 3})
    prior_row = prior.rows[0].model_copy(update={"attachment_listing":
        prior.rows[0].attachment_listing.model_copy(update={"attachments": [prior_item]})})
    prior = prior.model_copy(update={"rows": [prior_row, prior.rows[1]]})
    first = service_factory(handler=lambda request: httpx.Response(200, content=b"old"))[0].run(prior)

    current = prior.model_copy(update={"sheet_id": "different-sheet"})
    service, source = service_factory(handler=lambda request: httpx.Response(200, content=b"new"))
    result = service.run(current, ExportOptions(resume_manifest=first.export_dir / "manifest.json"))

    assert len(source.calls) == 1
    exported = result.export_dir / result.manifest.dossiers[0].attachments[0].relative_path
    assert exported.read_bytes() == b"new"
    assert result.manifest.dossiers[0].attachments[0].attachment_status.value == "downloaded"


def test_cold_cache_resume_rejects_tampered_size_evidence(service_factory):
    prior = snapshot(1, (1,))
    prior_item = prior.rows[0].attachment_listing.attachments[0].model_copy(update={"size_bytes": 3})
    prior_row = prior.rows[0].model_copy(update={"attachment_listing":
        prior.rows[0].attachment_listing.model_copy(update={"attachments": [prior_item]})})
    prior = prior.model_copy(update={"rows": [prior_row, prior.rows[1]]})
    first = service_factory(handler=lambda request: httpx.Response(200, content=b"old"))[0].run(prior)
    manifest = first.export_dir / "manifest.json"

    evidence_path = first.export_dir / "manifest.resume.json"
    evidence = json.loads(evidence_path.read_text())
    evidence["r1"]["a1"]["size_bytes"] = 4
    evidence_path.write_text(json.dumps(evidence))
    manifest_data = json.loads(manifest.read_text())
    manifest_data["dossiers"][0]["attachments"][0]["size_bytes"] = 4
    manifest.write_text(json.dumps(manifest_data))
    current_item = prior_item.model_copy(update={"size_bytes": 4})
    current_row = prior_row.model_copy(update={"attachment_listing":
        prior_row.attachment_listing.model_copy(update={"attachments": [current_item]})})
    current = prior.model_copy(update={"rows": [current_row, prior.rows[1]]})

    service, source = service_factory(handler=lambda request: httpx.Response(200, content=b"fresh"[:4]))
    result = service.run(current, ExportOptions(resume_manifest=manifest))

    assert len(source.calls) == 1
    exported = result.export_dir / result.manifest.dossiers[0].attachments[0].relative_path
    assert exported.read_bytes() == b"fres"
    assert result.manifest.dossiers[0].attachments[0].attachment_status.value == "downloaded"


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
