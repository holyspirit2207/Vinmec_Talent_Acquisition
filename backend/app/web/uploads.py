"""Loopback-only upload API."""

import json
from urllib.parse import quote
from urllib.parse import urlsplit
import re

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, StreamingResponse

from app.upload.candidates import candidate_listing, listing_from_records
from app.upload.form_mapping import FormMappingError
from app.storage import UploadStorage
from app.upload.store import UploadError, valid_id


router = APIRouter(prefix="/api/uploads", tags=["uploads"])
POST_BODY_MAX_BYTES = 64


def _error(exc: UploadError) -> JSONResponse:
    if exc.code in {"missing_required_header", "xlsx_too_large", "unsafe_archive"}:
        return JSONResponse({"error": {"code": exc.code}}, status_code=exc.status)
    return JSONResponse({"error": {"code": exc.code, "message": exc.message}}, status_code=exc.status)


def _validate_ids(session_id: str | None = None, file_id: str | None = None) -> None:
    if session_id is not None and not valid_id(session_id):
        raise UploadError(404, "upload_not_found", "Không tìm thấy phiên tải lên")
    if file_id is not None and not valid_id(file_id):
        raise UploadError(404, "file_not_found", "Không tìm thấy tệp")


def _store(request: Request) -> UploadStorage:
    store = request.app.state.storage.uploads
    if request.app.state.settings.demo_mode:
        store.ensure_available()
        return store
    peer = request.client.host if request.client else ""
    host = request.headers.get("host", "")
    host_match = re.fullmatch(r"(127\.0\.0\.1|localhost):([0-9]+)", host.lower())
    if (peer != "127.0.0.1" or host_match is None
            or not 1 <= int(host_match.group(2)) <= 65535):
        raise UploadError(403, "forbidden_client", "Chỉ cho phép truy cập từ máy cục bộ")
    origin = request.headers.get("origin")
    if origin:
        parsed = urlsplit(origin)
        expected = f"{request.url.scheme}://{host.lower()}"
        if parsed.geturl().lower().rstrip("/") != expected:
            raise UploadError(403, "forbidden_origin", "Origin không được phép")
    content_type = request.headers.get("content-type", "").split(";", 1)[0].lower()
    if request.method == "POST" and content_type != "application/json":
        raise UploadError(415, "unsupported_media_type", "Content-Type không được hỗ trợ")
    assignment = request.url.path.endswith("/assignment")
    if request.method == "PUT" and content_type != (
            "application/json" if assignment else "application/octet-stream"):
        raise UploadError(415, "unsupported_media_type", "Content-Type không được hỗ trợ")
    if not request.app.state.settings.ui_real_data_enabled:
        raise UploadError(403, "real_data_disabled", "Tính năng dữ liệu thật chưa được bật")
    store.ensure_available()
    store.sweep_expired()
    return store


def _content_length(request: Request, *, required: bool = False,
        maximum: int | None = None) -> int | None:
    raw = request.headers.get("content-length")
    if raw is None:
        if required:
            raise UploadError(411, "content_length_required", "Thiếu Content-Length")
        return None
    try:
        value = int(raw)
    except ValueError:
        raise UploadError(400, "invalid_content_length", "Content-Length không hợp lệ")
    if value < 0:
        raise UploadError(400, "invalid_content_length", "Content-Length không hợp lệ")
    if maximum is not None and value > maximum:
        raise UploadError(413, "request_too_large", "Nội dung yêu cầu vượt giới hạn")
    return value


@router.post("")
async def create_upload(request: Request):
    try:
        store = _store(request)
        declared = _content_length(request, required=True, maximum=POST_BODY_MAX_BYTES)
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > POST_BODY_MAX_BYTES:
                raise UploadError(413, "request_too_large", "Nội dung yêu cầu vượt giới hạn")
        if len(body) != declared:
            raise UploadError(400, "invalid_content_length", "Content-Length không hợp lệ")
        try:
            parsed = json.loads(body)
        except (ValueError, UnicodeDecodeError):
            raise UploadError(400, "invalid_body", "Nội dung yêu cầu phải là {}")
        if parsed != {}:
            raise UploadError(400, "invalid_body", "Nội dung yêu cầu phải là {}")
        return store.create_session()
    except UploadError as exc:
        return _error(exc)


@router.get("")
def saved_uploads(request: Request):
    try:
        store = _store(request)
        if not hasattr(store, "list_saved"):
            return {"enabled": False, "items": []}
        return {"enabled": True, "items": store.list_saved()}
    except UploadError as exc:
        return _error(exc)


async def _put(request: Request, session_id: str, name: str, kind: str):
    try:
        _validate_ids(session_id)
        return await _store(request).store_stream(session_id, kind, name, request.stream(),
            request.headers.get("content-length"))
    except FormMappingError as exc:
        return _error(UploadError(422, exc.code, exc.header))
    except UploadError as exc:
        return _error(exc)


@router.put("/{session_id}/sheet")
async def put_sheet(request: Request, session_id: str, name: str):
    return await _put(request, session_id, name, "sheet")


@router.put("/{session_id}/attachments")
async def put_attachment(request: Request, session_id: str, name: str):
    return await _put(request, session_id, name, "attachment")


@router.put("/{session_id}/attachments/{file_id}/assignment")
async def put_assignment(request: Request, session_id: str, file_id: str):
    try:
        _validate_ids(session_id, file_id)
        declared = _content_length(request, required=True, maximum=POST_BODY_MAX_BYTES)
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > POST_BODY_MAX_BYTES:
                raise UploadError(413, "request_too_large", "Nội dung yêu cầu vượt giới hạn")
        if len(body) != declared:
            raise UploadError(400, "invalid_content_length", "Content-Length không hợp lệ")
        try:
            parsed = json.loads(body)
        except (ValueError, UnicodeDecodeError):
            raise UploadError(400, "invalid_body", "Nội dung yêu cầu không hợp lệ")
        if set(parsed) != {"candidate_code"} or not (
                parsed["candidate_code"] is None or isinstance(parsed["candidate_code"], str)):
            raise UploadError(400, "invalid_body", "Nội dung yêu cầu không hợp lệ")
        return _store(request).assign_attachment(
            session_id, file_id, parsed["candidate_code"])
    except (TypeError, AttributeError):
        return _error(UploadError(400, "invalid_body", "Nội dung yêu cầu không hợp lệ"))
    except UploadError as exc:
        return _error(exc)


@router.get("/{session_id}")
def get_upload(request: Request, session_id: str):
    try:
        _validate_ids(session_id)
        store = _store(request)
        sheet_file, meta = store.open_sheet(session_id)
        try:
            if "candidate_records" in meta:
                result = listing_from_records(meta["candidate_records"], meta)
            else:
                result = candidate_listing(sheet_file, meta)
            return {**result, "saved": bool(meta.get("database_saved")),
                "database_mode": hasattr(store, "list_saved")}
        finally:
            if sheet_file is not None:
                sheet_file.close()
    except ValueError:
        return _error(UploadError(422, "invalid_uploaded_xlsx", "Bảng tính tải lên không hợp lệ"))
    except UploadError as exc:
        return _error(exc)


@router.get("/{session_id}/files/{file_id}")
def get_file(request: Request, session_id: str, file_id: str, mode: str = "download"):
    try:
        _validate_ids(session_id, file_id)
        handle, item = _store(request).find_file(session_id, file_id)
        if mode not in {"download", "preview"}:
            handle.close()
            raise UploadError(400, "invalid_mode", "Chế độ xem không hợp lệ")
        if mode == "preview" and item["extension"] != ".pdf":
            handle.close()
            raise UploadError(415, "download_only", "Loại tệp này chỉ hỗ trợ tải xuống")
        media = {".pdf": "application/pdf", ".docx":
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".xlsx":
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}[item["extension"]]
        disposition = "inline" if mode == "preview" else "attachment"
        headers = {"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer", "Content-Security-Policy": "sandbox; default-src 'none'",
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(item['display_name'], safe='')}"}
        def content():
            with handle:
                while chunk := handle.read(64 * 1024):
                    yield chunk
        return StreamingResponse(content(), media_type=media, headers=headers)
    except UploadError as exc:
        return _error(exc)


@router.delete("/{session_id}")
def delete_upload(request: Request, session_id: str):
    try:
        _validate_ids(session_id)
        _store(request).delete_session(session_id)
        return JSONResponse({}, status_code=200)
    except UploadError as exc:
        return _error(exc)
