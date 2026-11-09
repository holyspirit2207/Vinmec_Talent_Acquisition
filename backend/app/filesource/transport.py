"""An httpx transport that serves a fixed set of local attachments."""

from __future__ import annotations

from pathlib import Path, PurePosixPath
from urllib.parse import unquote

import httpx


class LocalFileTransport(httpx.BaseTransport):
    """Serve attachment IDs without making network requests."""

    def __init__(self, root: Path | str, files: dict[str, str]):
        self._root = Path(root).resolve()
        self._files = dict(files)

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        if request.method != "GET" or request.url.host != "local-attachments.invalid":
            return httpx.Response(404, request=request)
        raw = unquote(request.url.path).lstrip("/")
        if "/" in raw or "\\" in raw or raw in {"", ".", ".."}:
            return httpx.Response(404, request=request)
        relative = self._files.get(raw)
        if relative is None:
            return httpx.Response(404, request=request)
        parsed = PurePosixPath(relative)
        if parsed.is_absolute() or ".." in parsed.parts or "\\" in relative:
            return httpx.Response(404, request=request)
        path = self._root.joinpath(*parsed.parts).resolve()
        if not path.is_relative_to(self._root) or not path.is_file():
            return httpx.Response(404, request=request)
        try:
            content = path.read_bytes()
        except OSError:
            return httpx.Response(404, request=request)
        return httpx.Response(200, content=content, request=request)
