"""Access control for when the dashboard is on the internet (e.g. Render).

DASHBOARD_PASSWORD  browser login (HTTP Basic, any username) for every page.
CAPTURE_KEY         sent by the extension (and the nightly trigger) as the X-Capture-Key header.

Both are optional on your own PC, and required when running on Render.
"""

from __future__ import annotations

import base64
import binascii
import os
import secrets

from fastapi import Request
from fastapi.responses import JSONResponse, Response

from leadgen.config import env

OPEN_PATHS = {"/api/ping"}


def on_render() -> bool:
    return bool(os.environ.get("RENDER"))


def check_config() -> None:
    """Refuse to serve lead data publicly without protection."""
    if on_render():
        missing = [k for k in ("DASHBOARD_PASSWORD", "CAPTURE_KEY") if not env(k)]
        if missing:
            raise RuntimeError(f"Set {', '.join(missing)} in Render's environment settings; "
                               "the dashboard holds personal data and must not be public.")


def _same(a: str, b: str) -> bool:
    return secrets.compare_digest(a.encode(), b.encode())


def key_ok(request: Request) -> bool | None:
    """None if no key is configured, else whether the request carries the right one."""
    key = env("CAPTURE_KEY")
    if not key:
        return None
    return _same(request.headers.get("x-capture-key", ""), key)


def password_ok(request: Request, password: str) -> bool:
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("basic "):
        return False
    try:
        _, _, given = base64.b64decode(header[6:]).decode().partition(":")
    except (binascii.Error, UnicodeDecodeError):
        return False
    return _same(given, password)


async def middleware(request: Request, call_next):
    path = request.url.path
    if request.method == "OPTIONS" or path in OPEN_PATHS:
        return await call_next(request)
    if path.startswith("/api/"):
        if key_ok(request) is False:
            return JSONResponse({"ok": False, "error": "Wrong or missing capture key"}, status_code=401)
        return await call_next(request)
    password = env("DASHBOARD_PASSWORD")
    if password and not password_ok(request, password):
        return Response("Login required", status_code=401,
                        headers={"WWW-Authenticate": 'Basic realm="Lead-gen", charset="UTF-8"'})
    return await call_next(request)
