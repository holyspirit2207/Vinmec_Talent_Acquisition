"""Loopback-only upload API."""

from pathlib import Path
from urllib.parse import quote
from urllib.parse import urlsplit
import re

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse

from app.upload.candidates import candidate_listing
from app.upload.store import ID_RE, UploadError, UploadStore


router = APIRouter(prefix="/api/uploads", tags=["uploads"])


def _error(exc: UploadError) -> JSONResponse:
    return JSONResponse({"error": {"code": exc.code, "message": exc.message}}, status_code=exc.status)


def _store(request: Request, session_id: str | None = None,
        file_id: str | None = None) -> UploadStore:
    peer = request.client.host if request.client else ""
    host = request.headers.get("host", "")
    host_match = re.fullmatch(r"(127\.0\.0\.1|localhost):([0-9]+)", host.lower())
    if (peer not in {"127.0.0.1", "::1"} or host_match is None
            or not 1 <= int(host_match.group(2)) <= 65535):
        raise UploadError(403, "forbidden_client", "Chỉ cho phép truy cập từ máy cục bộ")
    origin = request.headers.get("origin")
    if origin:
        parsed = urlsplit(origin)
        if parsed.scheme not in {"http", "https"} or parsed.netloc.lower() != host.lower():
            raise UploadError(403, "forbidden_origin", "Origin không được phép")
    content_type = request.headers.get("content-type", "").split(";", 1)[0].lower()
    if request.method == "POST" and content_type != "application/json":
        raise UploadError(415, "unsupported_media_type", "Content-Type không được hỗ trợ")
    if request.method == "PUT" and content_type != "application/octet-stream":
        raise UploadError(415, "unsupported_media_type", "Content-Type không được hỗ trợ")
    if not request.app.state.settings.ui_real_data_enabled:
        raise UploadError(403, "real_data_disabled", "Tính năng dữ liệu thật chưa được bật")
    store = UploadStore(request.app.state.settings.data_dir)
    store.ensure_available()
    if session_id is not None and ID_RE.fullmatch(session_id) is None:
        raise UploadError(404, "upload_not_found", "Không tìm thấy phiên tải lên")
    if file_id is not None and ID_RE.fullmatch(file_id) is None:
        raise UploadError(404, "file_not_found", "Không tìm thấy tệp")
    store.sweep_expired()
    return store


@router.post("")
async def create_upload(request: Request):
    try:
        try:
            body = await request.json()
        except ValueError:
            raise UploadError(400, "invalid_body", "Nội dung yêu cầu phải là {}")
        if body != {}:
            raise UploadError(400, "invalid_body", "Nội dung yêu cầu phải là {}")
        return _store(request).create_session()
    except UploadError as exc:
        return _error(exc)


async def _put(request: Request, session_id: str, name: str, kind: str):
    try:
        return await _store(request, session_id).store_stream(session_id, kind, name, request.stream(),
            request.headers.get("content-length"))
    except UploadError as exc:
        return _error(exc)


@router.put("/{session_id}/sheet")
async def put_sheet(request: Request, session_id: str, name: str):
    return await _put(request, session_id, name, "sheet")


@router.put("/{session_id}/attachments")
async def put_attachment(request: Request, session_id: str, name: str):
    return await _put(request, session_id, name, "attachment")


@router.get("/{session_id}")
def get_upload(request: Request, session_id: str):
    try:
        session, meta = _store(request, session_id).get_session(session_id)
        return candidate_listing(session, meta)
    except UploadError as exc:
        return _error(exc)


@router.get("/{session_id}/files/{file_id}")
def get_file(request: Request, session_id: str, file_id: str, mode: str = "download"):
    try:
        path, item = _store(request, session_id, file_id).find_file(session_id, file_id)
        if mode not in {"download", "preview"}:
            raise UploadError(400, "invalid_mode", "Chế độ xem không hợp lệ")
        if mode == "preview" and item["extension"] != ".pdf":
            raise UploadError(415, "download_only", "Loại tệp này chỉ hỗ trợ tải xuống")
        media = {".pdf": "application/pdf", ".docx":
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".xlsx":
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}[item["extension"]]
        disposition = "inline" if mode == "preview" else "attachment"
        headers = {"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer", "Content-Security-Policy": "sandbox; default-src 'none'",
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(item['display_name'], safe='')}"}
        return FileResponse(Path(path), media_type=media, headers=headers)
    except UploadError as exc:
        return _error(exc)


@router.delete("/{session_id}")
def delete_upload(request: Request, session_id: str):
    try:
        _store(request, session_id).delete_session(session_id)
        return JSONResponse({}, status_code=200)
    except UploadError as exc:
        return _error(exc)
