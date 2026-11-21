"""Serve the three fixed, dependency-free UI files."""

from pathlib import Path
import re

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse

from .staff_auth import login_response

router = APIRouter()
STATIC = Path(__file__).with_name("static")
CSP = "default-src 'self'; frame-ancestors 'none'"


def asset(name: str, media_type: str) -> FileResponse:
    return FileResponse(
        STATIC / name,
        media_type=media_type,
        headers={"Content-Security-Policy": CSP, "Cache-Control": "no-cache"},
    )


@router.get("/", include_in_schema=False)
def root():
    return RedirectResponse(url="/ui", status_code=307)


@router.get("/ui", include_in_schema=False)
def page():
    return asset("index.html", "text/html; charset=utf-8")


@router.get("/demo/login", include_in_schema=False)
def login_page():
    return login_response(demo=True)


@router.get("/login", include_in_schema=False)
def staff_login_page():
    return login_response()


@router.get("/api/demo", include_in_schema=False)
def demo_config(request: Request):
    settings = request.app.state.settings
    return {"enabled": settings.demo_mode, "session_id": settings.demo_session_id}


@router.get("/api/auth", include_in_schema=False)
def auth_config(request: Request):
    return {"staff_auth": request.app.state.settings.staff_auth_enabled}


@router.get("/ui/app.css", include_in_schema=False)
def stylesheet():
    return asset("app.css", "text/css; charset=utf-8")


@router.get("/ui/app.js", include_in_schema=False)
def script():
    return asset("app.js", "text/javascript; charset=utf-8")


FONT_NAME = re.compile(
    r"be-vietnam-pro-(latin|latin-ext|vietnamese)-(400|600|700)-normal\.woff2"
)


@router.get("/ui/fonts/{name}", include_in_schema=False)
def font(name: str):
    if name == "OFL.txt":
        return asset("fonts/OFL.txt", "text/plain; charset=utf-8")
    if FONT_NAME.fullmatch(name):
        return asset(f"fonts/{name}", "font/woff2")
    raise HTTPException(status_code=404)


@router.get("/ui/{path:path}", include_in_schema=False)
def unknown_asset(path: str):
    raise HTTPException(status_code=404)
