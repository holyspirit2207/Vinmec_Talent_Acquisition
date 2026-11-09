"""Serve the three fixed, dependency-free UI files."""

from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

router = APIRouter()
STATIC = Path(__file__).with_name("static")
CSP = "default-src 'self'; frame-ancestors 'none'"


def asset(name: str, media_type: str) -> FileResponse:
    return FileResponse(STATIC / name, media_type=media_type, headers={"Content-Security-Policy": CSP})


@router.get("/ui", include_in_schema=False)
def page():
    return asset("index.html", "text/html; charset=utf-8")


@router.get("/ui/app.css", include_in_schema=False)
def stylesheet():
    return asset("app.css", "text/css; charset=utf-8")


@router.get("/ui/app.js", include_in_schema=False)
def script():
    return asset("app.js", "text/javascript; charset=utf-8")


@router.get("/ui/{path:path}", include_in_schema=False)
def unknown_asset(path: str):
    raise HTTPException(status_code=404)
