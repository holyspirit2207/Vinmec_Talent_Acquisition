"""Ephemeral, token-safe Smartsheet connection preview routes."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import secrets
import threading
import time
from typing import Callable

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from app.contracts import ConnectorError
from app.smartsheet.client import ReadOnlyClient
from app.upload.form_mapping import FORM_HEADERS, recognized_headers


router = APIRouter(prefix="/api/smartsheet", tags=["smartsheet-preview"])
_TTL_SECONDS = 15 * 60
_MAX_HANDLES = 4


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ConnectBody(_Body):
    token: SecretStr
    sheet_id: str = Field(min_length=1, max_length=20, pattern=r"^[0-9]+$")
    confirm_real_data: bool

    @field_validator("token")
    @classmethod
    def printable_token(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value()
        if not 1 <= len(raw) <= 200 or not all(character.isprintable() for character in raw):
            raise ValueError("invalid token")
        return value


class HandleBody(_Body):
    handle: str = Field(min_length=1, max_length=128)


@dataclass
class _Connection:
    client: ReadOnlyClient
    sheet_id: str
    expires_at: float


class ConnectionStore:
    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._items: OrderedDict[str, _Connection] = OrderedDict()
        self._lock = threading.Lock()

    def add(self, client: ReadOnlyClient, sheet_id: str) -> str:
        with self._lock:
            now = self._clock()
            self._purge(now)
            while len(self._items) >= _MAX_HANDLES:
                self._items.popitem(last=False)
            handle = secrets.token_urlsafe(32)
            self._items[handle] = _Connection(client, sheet_id, now + _TTL_SECONDS)
            return handle

    def get(self, handle: str) -> _Connection | None:
        with self._lock:
            now = self._clock()
            self._purge(now)
            return self._items.get(handle)

    def remove(self, handle: str) -> bool:
        with self._lock:
            return self._items.pop(handle, None) is not None

    def _purge(self, now: float) -> None:
        expired = [key for key, item in self._items.items() if item.expires_at <= now]
        for key in expired:
            del self._items[key]


def _error(code: str, status: int) -> JSONResponse:
    return JSONResponse({"error": {"code": code}}, status_code=status)


@router.post("/connect")
def connect(body: ConnectBody, request: Request):
    if not request.app.state.settings.ui_real_data_enabled:
        return _error("real_data_disabled", 403)
    if body.confirm_real_data is not True:
        return _error("confirmation_required", 403)
    client = ReadOnlyClient(
        region=request.app.state.settings.smartsheet_region,
        token=body.token.get_secret_value(),
        transport=request.app.state.smartsheet_transport,
    )
    handle = request.app.state.smartsheet_connections.add(client, body.sheet_id)
    return {"handle": handle, "expires_in": _TTL_SECONDS}


@router.post("/preview")
def preview(body: HandleBody, request: Request):
    connection = request.app.state.smartsheet_connections.get(body.handle)
    if connection is None:
        return _error("handle_expired", 404)
    try:
        sheet = connection.client.get(
            f"/sheets/{connection.sheet_id}", params={"page": 1, "pageSize": 1}
        )
        name = sheet.get("name")
        total_rows = sheet.get("totalRowCount")
        columns = sheet.get("columns")
        if (
            not isinstance(name, str) or not isinstance(total_rows, int)
            or total_rows < 0 or not isinstance(columns, list)
        ):
            return _error("invalid_response", 502)
        titles = [column.get("title") for column in columns if isinstance(column, dict)]
        if len(titles) != len(columns) or not all(isinstance(title, str) for title in titles):
            return _error("invalid_response", 502)
        return {
            "sheet_name": name,
            "row_count": total_rows,
            "column_count": len(columns),
            "recognized_form_columns": len(recognized_headers(titles)),
            "form_columns_total": len(FORM_HEADERS),
        }
    except ConnectorError as exc:
        mapping = {
            "auth_invalid": ("token_invalid", 401),
            "forbidden": ("forbidden", 403),
            "not_found": ("sheet_not_found", 404),
            "rate_limited": ("rate_limited", 429),
            "timeout": ("connection_failed", 502),
            "network": ("connection_failed", 502),
        }
        code, status = mapping.get(exc.error.code, ("invalid_response", 502))
        return _error(code, status)


@router.post("/disconnect")
def disconnect(body: HandleBody, request: Request):
    if not request.app.state.smartsheet_connections.remove(body.handle):
        return _error("handle_expired", 404)
    return {}
