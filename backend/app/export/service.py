"""Sequential export orchestration over a frozen ImportSnapshot."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
import json
from pathlib import Path, PurePosixPath
import shutil
from typing import Callable
from uuid import uuid4

import httpx

from app.contracts import (AttachmentDisposition, AttachmentSource, CandidateDossier, ErrorInfo,
    ExportCounts, ExportedAttachment, ExportManifest, ImportSnapshot, ListingStatus, ResultStatus,
    SourceAttachment, SourceRow)
from .downloader import DownloadFailure, DownloadPolicy, FileDownloader, RequestPacer
from .manifest import read_manifest, read_resume_evidence, write_manifest, write_resume_evidence
from .packager import package_directory
from .sanitize import attachment_name, candidate_folder, contained
from .storage import AttachmentCache, hash_file
from .workbook import write_workbook


def _error(code: str, message: str | None = None) -> ErrorInfo:
    return ErrorInfo(code=code, message=message or code)


@dataclass(frozen=True)
class ExportOptions:
    row_ids: frozenset[str] | None = None
    date_field: str | None = None
    date_from: date | None = None
    date_to: date | None = None
    quarter: tuple[int, int] | None = None
    requests_per_minute: int = 0
    estimated_bytes: int = 0
    folders_only: bool = False
    resume_manifest: Path | None = None


@dataclass(frozen=True)
class ExportProgress:
    complete: int
    partial: int
    failed: int


@dataclass(frozen=True)
class ExportResult:
    manifest: ExportManifest
    export_dir: Path
    zip_path: Path | None
    progress: ExportProgress


def _parse_date(value: object) -> date | None:
    if isinstance(value, datetime): return value.date()
    if isinstance(value, date): return value
    if not isinstance(value, str): return None
    text = value.strip()
    for candidate in (text, text[:10]):
        try: return date.fromisoformat(candidate)
        except ValueError: pass
    for form in ("%d/%m/%Y", "%m/%d/%Y"):
        try: return datetime.strptime(text, form).date()
        except ValueError: pass
    return None


class ExportService:
    def __init__(self, source: AttachmentSource, *, data_dir: Path, output_dir: Path,
                 transport: httpx.BaseTransport | None = None,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 clock: Callable[[], float] | None = None, sleep: Callable[[float], None] | None = None,
                 free_space: Callable[[Path], int] | None = None,
                 download_policy: DownloadPolicy = DownloadPolicy()):
        import time
        self.source, self.data_dir, self.output_dir = source, Path(data_dir), Path(output_dir)
        self.transport, self.now = transport, now
        self.clock, self.sleep = clock or time.monotonic, sleep or time.sleep
        self.free_space = free_space or (lambda path: shutil.disk_usage(path).free)
        self.download_policy = download_policy

    def _selected(self, snapshot: ImportSnapshot, options: ExportOptions) -> list[SourceRow]:
        rows = [row for row in snapshot.rows if not row.is_placeholder]
        if options.row_ids is not None:
            rows = [row for row in rows if row.row_id in options.row_ids]
        if options.date_field or options.quarter or options.date_from or options.date_to:
            column = next((column for column in snapshot.columns
                           if column.column_id == options.date_field or column.title == options.date_field), None)
            if column is None:
                return []
            filtered = []
            for row in rows:
                cell = next((cell for cell in row.cells if cell.column_id == column.column_id), None)
                value = _parse_date(cell.raw_value if cell else None)
                if value is None: continue
                if options.quarter:
                    year, quarter = options.quarter
                    if value.year != year or (value.month - 1) // 3 + 1 != quarter: continue
                if options.date_from and value < options.date_from: continue
                if options.date_to and value > options.date_to: continue
                filtered.append(row)
            rows = filtered
        return rows

    def _copy(self, source: Path, destination: Path) -> None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        part = destination.with_name(destination.name + ".part")
        shutil.copyfile(source, part); part.replace(destination)

    def run(self, snapshot: ImportSnapshot, options: ExportOptions = ExportOptions()) -> ExportResult:
        self._active_downloader = None
        try:
            return self._run(snapshot, options)
        finally:
            if self._active_downloader is not None:
                self._active_downloader.close()
                self._active_downloader = None

    def _run(self, snapshot: ImportSnapshot, options: ExportOptions) -> ExportResult:
        parent = self.output_dir.resolve()
        probe = parent
        while not probe.exists() and probe != probe.parent:
            probe = probe.parent
        if options.estimated_bytes and self.free_space(probe) < options.estimated_bytes:
            raise RuntimeError("Không đủ dung lượng trống để bắt đầu xuất hồ sơ")
        parent.mkdir(parents=True, exist_ok=True)
        created = self.now().astimezone(timezone.utc)
        export_id = "export_" + created.strftime("%Y%m%dT%H%M%SZ") + "_" + uuid4().hex[:12]
        export_dir = contained(parent, export_id)
        zip_path = None if options.folders_only else contained(parent, export_id + ".zip")
        selected = self._selected(snapshot, options)
        export_dir.mkdir(parents=True, exist_ok=False)
        (export_dir / "candidates").mkdir(exist_ok=True)
        cache = AttachmentCache(self.data_dir)
        pacer = RequestPacer(options.requests_per_minute, clock=self.clock, sleep=self.sleep)
        downloader = FileDownloader(self.source, transport=self.transport, policy=self.download_policy,
                                    sleep=self.sleep, clock=self.clock, pacer=pacer)
        self._active_downloader = downloader
        previous = read_manifest(options.resume_manifest) if options.resume_manifest else None
        resume_evidence = read_resume_evidence(options.resume_manifest) if options.resume_manifest else {}
        if previous is not None and previous.sheet_id != snapshot.sheet_id:
            previous, resume_evidence = None, {}
        previous_complete = {d.row_id: d for d in previous.dossiers if d.status == ResultStatus.complete} if previous else {}
        dossiers: list[CandidateDossier] = []
        manifest_errors = list(snapshot.errors)
        downloaded = external = failed_files = 0
        for row in selected:
            folder_rel = f"candidates/{candidate_folder(row.candidate_code, row.row_id)}"
            folder = contained(export_dir, *folder_rel.split("/")); folder.mkdir(parents=True, exist_ok=True)
            attachments: list[ExportedAttachment] = []
            row_errors = list(row.anomalies)
            listing_failed = row.attachment_listing.status == ListingStatus.failed
            if listing_failed:
                row_errors.append(row.attachment_listing.error or _error("attachment_listing_failed"))
            old = previous_complete.get(row.row_id)
            old_by_id = {item.attachment_id: item for item in old.attachments} if old else {}
            for item in row.attachment_listing.attachments:
                if item.parent_type == "SHEET":
                    continue
                if item.attachment_type != "FILE":
                    if item.external_url:
                        external += 1
                        attachments.append(ExportedAttachment(attachment_id=item.attachment_id, original_name=item.name,
                            status=ResultStatus.complete, external_url=item.external_url, row_id=row.row_id,
                            parent_type=item.parent_type, parent_id=item.parent_id, attachment_type=item.attachment_type,
                            attachment_status=AttachmentDisposition.external_link))
                    else:
                        attachments.append(ExportedAttachment(attachment_id=item.attachment_id, original_name=item.name,
                            status=ResultStatus.complete, row_id=row.row_id, parent_type=item.parent_type,
                            parent_id=item.parent_id, attachment_type=item.attachment_type,
                            attachment_status=AttachmentDisposition.skipped))
                    continue
                relative = f"{folder_rel}/{attachment_name(item.attachment_id, item.name)}"
                destination = contained(export_dir, *relative.split("/"))
                hit = cache.lookup(snapshot.sheet_id, row.row_id, item)
                prior = old_by_id.get(item.attachment_id)
                row_evidence = resume_evidence.get(row.row_id, {})
                prior_identity = row_evidence.get(item.attachment_id) if isinstance(row_evidence, dict) else None
                identity_matches = prior_identity == {"version": item.version, "size_bytes": item.size_bytes}
                expected_size_matches = (item.size_bytes is None or
                                         prior is not None and prior.size_bytes == item.size_bytes)
                try:
                    if hit:
                        cached, size, digest = hit
                        self._copy(cached, destination)
                        disposition = AttachmentDisposition.cached
                    elif (prior and prior.sha256 and options.resume_manifest and identity_matches and
                          expected_size_matches):
                        try:
                            old_root = options.resume_manifest.parent.resolve()
                            prior_path = str(prior.relative_path)
                            parsed_prior = PurePosixPath(prior_path)
                            if "\\" in prior_path or parsed_prior.is_absolute() or ".." in parsed_prior.parts:
                                raise ValueError("unsafe resume path")
                            old_file = contained(old_root, *parsed_prior.parts)
                            size, digest = hash_file(old_file)
                            reusable = (digest == prior.sha256 and size == prior.size_bytes and
                                        (item.size_bytes is None or size == item.size_bytes))
                        except (OSError, ValueError):
                            reusable = False
                        if reusable:
                            try:
                                self._copy(old_file, destination)
                            except OSError:
                                reusable = False
                        if reusable:
                            cache.store(snapshot.sheet_id, row.row_id, item, destination, size, digest)
                            disposition = AttachmentDisposition.cached
                        else:
                            size, digest = downloader.download(snapshot.sheet_id, item, destination)
                            cache.store(snapshot.sheet_id, row.row_id, item, destination, size, digest)
                            disposition = AttachmentDisposition.downloaded
                    else:
                        size, digest = downloader.download(snapshot.sheet_id, item, destination)
                        cache.store(snapshot.sheet_id, row.row_id, item, destination, size, digest)
                        disposition = AttachmentDisposition.downloaded
                    downloaded += 1
                    attachments.append(ExportedAttachment(attachment_id=item.attachment_id, original_name=item.name,
                        status=ResultStatus.complete, relative_path=relative, size_bytes=size, sha256=digest,
                        row_id=row.row_id, parent_type=item.parent_type, parent_id=item.parent_id,
                        attachment_type=item.attachment_type, attachment_status=disposition))
                except DownloadFailure as exc:
                    failed_files += 1; row_errors.append(exc.error)
                    attachments.append(ExportedAttachment(attachment_id=item.attachment_id, original_name=item.name,
                        status=ResultStatus.failed, error=exc.error, row_id=row.row_id, parent_type=item.parent_type,
                        parent_id=item.parent_id, attachment_type=item.attachment_type,
                        attachment_status=AttachmentDisposition.failed))
                except (OSError, ValueError):
                    error = _error("cache_invalid")
                    failed_files += 1; row_errors.append(error)
                    attachments.append(ExportedAttachment(attachment_id=item.attachment_id, original_name=item.name,
                        status=ResultStatus.failed, error=error, row_id=row.row_id, parent_type=item.parent_type,
                        parent_id=item.parent_id, attachment_type=item.attachment_type,
                        attachment_status=AttachmentDisposition.failed))
            direct = [value for value in attachments if value.attachment_type == "FILE"]
            all_direct_failed = bool(direct) and all(value.status == ResultStatus.failed for value in direct)
            row_status = (ResultStatus.failed if listing_failed or all_direct_failed else
                          ResultStatus.partial if row_errors else ResultStatus.complete)
            dossier = CandidateDossier(sheet_id=snapshot.sheet_id, row_id=row.row_id,
                candidate_code=row.candidate_code, source_row_number=row.row_number, status=row_status,
                fields=row.cells, attachments=attachments, errors=row_errors, folder=folder_rel)
            dossiers.append(dossier)
            (folder / "dossier.json").write_text(dossier.model_dump_json(indent=2), encoding="utf-8")
        if snapshot.version_changed_during_import:
            manifest_errors.append(_error("source_version_changed"))
        if not snapshot.coverage.complete:
            manifest_errors.append(_error("incomplete_coverage"))
        if not selected:
            status = ResultStatus.failed
            manifest_errors.append(_error("no_usable_rows"))
        elif manifest_errors or any(d.status != ResultStatus.complete for d in dossiers):
            status = ResultStatus.partial
            if not manifest_errors: manifest_errors.append(_error("candidate_incomplete"))
        else:
            status = ResultStatus.complete
        sheet_attachments = [ExportedAttachment(attachment_id=item.attachment_id, original_name=item.name,
            status=ResultStatus.complete, external_url=item.external_url, parent_type=item.parent_type,
            parent_id=item.parent_id, attachment_type=item.attachment_type,
            attachment_status=AttachmentDisposition.external_link if item.external_url else AttachmentDisposition.skipped)
            for item in snapshot.sheet_attachments]
        counts = ExportCounts(candidates=len(dossiers), placeholders=snapshot.counts.placeholders,
            row_attachments=sum(len(d.attachments) for d in dossiers), downloaded=downloaded,
            external=external, failed=failed_files)
        manifest = ExportManifest(export_id=export_id, sheet_id=snapshot.sheet_id, created_at=created,
            status=status, dossiers=dossiers, errors=manifest_errors, sheet_name=snapshot.sheet_name,
            source_version=snapshot.source_version, sheet_attachments=sheet_attachments, counts=counts)
        manifest_path = export_dir / "manifest.json"
        write_manifest(manifest_path, manifest)
        evidence = {row.row_id: {item.attachment_id: {"version": item.version, "size_bytes": item.size_bytes}
                    for item in row.attachment_listing.attachments if item.attachment_type == "FILE"}
                    for row in selected}
        write_resume_evidence(manifest_path, evidence)
        try:
            write_workbook(export_dir / "candidates.xlsx", snapshot, manifest)
            if zip_path is not None: package_directory(export_dir, zip_path)
        except OSError:
            package_error = _error("package_unwritable")
            manifest = manifest.model_copy(update={"status": ResultStatus.failed,
                "errors": [*manifest.errors, package_error]})
            write_manifest(export_dir / "manifest.json", manifest)
            zip_path = None
        progress = ExportProgress(complete=sum(d.status == ResultStatus.complete for d in dossiers),
            partial=sum(d.status == ResultStatus.partial for d in dossiers),
            failed=sum(d.status == ResultStatus.failed for d in dossiers))
        return ExportResult(manifest, export_dir, zip_path, progress)

    export = run


def export_snapshot(snapshot: ImportSnapshot, source: AttachmentSource, *, data_dir: Path,
                    output_dir: Path, options: ExportOptions = ExportOptions(), **kwargs) -> ExportResult:
    """Functional entry point for callers that do not need to retain a service."""
    return ExportService(source, data_dir=data_dir, output_dir=output_dir, **kwargs).run(snapshot, options)
