"""Request id, timing and security headers for every request."""

from __future__ import annotations

import json
import logging
import re
import secrets
import sqlite3
import time
from collections.abc import Callable
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse

from .services import attachments, logs, pictures

logger = logging.getLogger("nexdiary.api")


def _database_busy(exc: BaseException) -> bool:
    """SQLite's "database is locked" (or "busy"), however deep in the chain of causes."""
    seen: BaseException | None = exc
    while seen is not None:
        if isinstance(seen, sqlite3.OperationalError) and ("locked" in str(seen) or "busy" in str(seen)):
            return True
        # SQLAlchemy keeps the driver's error as ``orig`` (and as the cause, when it raised it itself).
        seen = getattr(seen, "orig", None) or seen.__cause__ or seen.__context__
    return False


#: Paths whose calls explain nothing but fill the log.
QUIET_PATHS = ("/api/health", "/api/logs")
SLOW_MS = 3000
#: What takes long by nature: backups grow with the diaries.
SLOW_EXPECTED = ("/api/backups", "/api/server/storage")

#: The interface sets inline styles, hence 'unsafe-inline' for styles only. Scripts stay strict.
#: ``blob:`` for images: a picture is shown before it is uploaded. The service worker (``/sw.js``, Web Push), the
#: worker of the PDF reader (pdf.js) and the manifest come from the site itself, said out loud: a ``worker-src 'none'``
#: here once broke Web Push in Nexview. ``media-src`` for the videos and sounds of a day (``blob:``: a recording is
#: played back before it is uploaded).
CSP = (
    b"default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; "
    b"font-src 'self' data:; connect-src 'self'; worker-src 'self'; manifest-src 'self'; frame-ancestors 'none'; "
    b"base-uri 'self'; form-action 'self'; object-src 'none'"
)
SECURITY_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (b"content-security-policy", CSP),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"same-origin"),
    (b"x-frame-options", b"DENY"),
    # The microphone for a recording attached to a day, and only for nexdiary's own pages.
    (b"permissions-policy", b"camera=(), microphone=(self), geolocation=()"),
)


def forwarded_proto(headers: Any) -> str:
    """``http`` or ``https`` as ``X-Forwarded-Proto`` says it, else an empty text. Of a list the RIGHTMOST value counts:
    it is the one the proxy nearest to the app appended, while the first can be sent by the visitor himself. With
    several header lines the last one counts. Case does not matter."""
    said = ""
    for name, value in headers:
        if name == b"x-forwarded-proto":
            said = value.decode("latin-1").rsplit(",", 1)[-1].strip().lower()
    return said if said in ("http", "https") else ""


class ForwardedProtoMiddleware:
    """The scheme a TLS-ending proxy says it received the request with (``X-Forwarded-Proto``), believed only when the
    connection comes from a proxy named in ``NEXDIARY_TRUSTED_PROXIES``: the list the sign-in brake already trusts for
    ``X-Forwarded-For``. Nothing else of the proxy's headers is taken (not the host, not the port). Without that
    setting, or from any other sender, the scheme stays what the connection is (uvicorn starts with
    ``--no-proxy-headers``). It is what makes ``request.base_url`` and the card of the authentik button see
    ``https://`` behind a proxy, so that it stops warning about an address the sign-in does not use.

    Pure ASGI, so streaming responses and WebSockets are not buffered."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Callable, send: Callable) -> None:
        if scope["type"] in ("http", "websocket"):
            scheme = self._scheme(scope)
            if scheme:
                scope = {**scope, "scheme": scheme}
        await self.app(scope, receive, send)

    @staticmethod
    def _scheme(scope: dict) -> str:
        from .deps import is_trusted_proxy

        peer = scope.get("client")
        if not peer or not is_trusted_proxy(str(peer[0])):
            return ""
        said = forwarded_proto(scope.get("headers", []))
        if not said:
            return ""
        if scope["type"] == "websocket":
            return "wss" if said == "https" else "ws"
        return said


class RequestContextMiddleware:
    """Pure ASGI, so streaming responses and WebSockets are not buffered."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Callable, send: Callable) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        request_id = secrets.token_hex(3)
        scope.setdefault("state", {})["request_id"] = request_id
        token = logs.bind_request(request_id)
        start = time.perf_counter()
        status = 0
        path = scope.get("path", "?")

        async def send_wrapper(message: dict) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = message.setdefault("headers", [])
                headers.append((b"x-request-id", request_id.encode("ascii")))
                # A response that brings its own policy keeps it; every other gets the app's.
                present = {name.lower() for name, _value in headers}
                headers.extend(header for header in SECURITY_HEADERS if header[0] not in present)
                # What the API answers is a diary: kept by no browser and no proxy, unless a route says otherwise
                # (the own photos and the profile pictures, under addresses that change with them).
                if path.startswith("/api/") and b"cache-control" not in present:
                    headers.append((b"cache-control", b"no-store"))
            await send(message)

        method = scope.get("method", "WS")
        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:
            duration = (time.perf_counter() - start) * 1000
            logger.exception("Unhandled error on %s %s after %dms", method, path, duration)
            raise
        else:
            if scope["type"] != "http":
                return
            duration = (time.perf_counter() - start) * 1000
            if status >= 500:
                logger.error("%s %s -> %s in %dms", method, path, status, duration)
            elif duration >= SLOW_MS and not path.startswith(QUIET_PATHS + SLOW_EXPECTED):
                logger.warning("Slow request: %s %s -> %s in %dms", method, path, status, duration)
            elif not path.startswith(QUIET_PATHS):
                logger.debug("%s %s -> %s in %dms", method, path, status, duration)
        finally:
            logs.unbind_request(token)


#: Methods that change something. They must name their browser tab (see ``GuardMiddleware``).
CHANGING = frozenset({"POST", "PUT", "PATCH", "DELETE"})
CLIENT_HEADER = b"x-nexdiary-client"
CLIENT_PATTERN = re.compile(rb"^[A-Za-z0-9_-]{8,64}$")
#: The API for programs: a token in ``Authorization``, no tab, an ``Origin`` refused (``routers/v1.py``).
API_PREFIX = "/api/v1/"
#: The routes of the iPhone and iPad app (module geraete): a device key in ``Authorization``, never a cookie, so no
#: page elsewhere can make a browser send one; the two pickups of a pairing carry their own secret.
APP_PREFIX = "/api/app/1/"
#: The browser routes of the device module (``routers/geraete.py``).
DEVICE_BROWSER_PREFIXES = ("/api/app-pairing", "/api/app-devices", "/api/app-connect")
DEVICE_BROWSER_OPERATOR = re.compile(r"^/api/server/accounts/[^/]+/devices(/[^/]+)?$")
#: The routes of programs, without a tab of nexdiary's pages: AI tools (``routers/mcp.py``: ``/api/mcp`` with a key,
#: the program's side of OAuth) and the other nex apps (``routers/verbinden.py``: token, revoke, retire). The consents
#: (``/api/oauth/authorize``, ``/api/connect/consent``) and the starts are a page's and need the tab.
PROGRAM_PATHS = ("/api/mcp", "/api/oauth/register", "/api/oauth/token", "/api/oauth/revoke", "/api/connect/token",
                 "/api/connect/revoke", "/api/connect/retire")
#: Largest body an ordinary request may carry (a day's page is the largest).
MAX_BODY = 16 * 1024 * 1024
#: Where another limit holds, checked while streaming: a backup brought in from elsewhere, every route that takes
#: a picture, whose decoder says the same number (``pictures.MAX_BYTES``), and the attachments of a day, whose route
#: holds a body to the operator's limit for its kind while it comes (this is the largest the operator may set).
LARGE_BODIES = {
    "/api/backups/upload": 1024**4,
    # The same upload on the way of the shared module sicherung (Settings, Storage and backups).
    "/api/server/storage/backups/upload": 1024**4,
    "/api/attachments": (attachments.VIDEO_MAX_MB + 1) * 1024 * 1024,
    "/api/auth/avatar": pictures.MAX_BYTES,
    "/api/photos": pictures.MAX_BYTES,
    "/api/capsules/photos": pictures.MAX_BYTES,
    "/api/app/1/capsules/photos": pictures.MAX_BYTES,
}
#: The photo of a day from the app: its id stands in the path (``PUT /api/app/1/photos/{photo_id}``).
APP_PHOTO = re.compile(r"/api/app/1/photos/[^/]+")


def body_limit(path: str) -> int:
    """The largest body this route takes."""
    if APP_PHOTO.fullmatch(path):
        return pictures.MAX_BYTES
    return LARGE_BODIES.get(path, MAX_BODY)


def _too_large(limit: int) -> tuple[dict, dict]:
    return _refuse(413, "too_large", "The request is too large.", max_mb=limit // (1024 * 1024))


class BodyTooLarge(Exception):
    pass


def _refuse(status: int, code: str, text: str, **values: object) -> tuple[dict, dict]:
    body = json.dumps({"detail": {"code": code, "message": text, **values}}).encode()
    start = {
        "type": "http.response.start",
        "status": status,
        "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
    }
    return start, {"type": "http.response.body", "body": body}


class GuardMiddleware:
    """Two walls in front of every route, including routes still to come.

    * **A change must name its tab** in ``X-Nexdiary-Client``. A page on another site can make a browser
      send a form, but not a request with a header of its own (that needs CORS, which nexdiary does not allow): so
      the header is the wall against cross-site requests too.
    * **A body has a size limit** before anything reads it: the declared length is checked first, and a body sent
      without one is counted while it arrives.
    """

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Callable, send: Callable) -> None:
        if scope["type"] != "http" or not scope.get("path", "").startswith("/api/"):
            await self.app(scope, receive, send)
            return
        headers = dict(scope.get("headers") or [])
        # The API for programs needs a token in ``Authorization`` instead, and refuses a request with an ``Origin``.
        exempt = (scope["path"].startswith((API_PREFIX, APP_PREFIX)) or scope["path"] in PROGRAM_PATHS
                  # A device's key at the browser routes of the device module: the module itself answers
                  # ``403 browser_only`` (a key carries no tab, and a cookie never rides along with it there).
                  or ((scope["path"].startswith(DEVICE_BROWSER_PREFIXES)
                       or DEVICE_BROWSER_OPERATOR.match(scope["path"]) is not None)
                      and headers.get(b"authorization", b"")[:7].lower() == b"bearer "))
        if scope.get("method") in CHANGING and not exempt and not CLIENT_PATTERN.match(headers.get(CLIENT_HEADER, b"")):
            for message in _refuse(400, "client_required", "Changes need the header X-Nexdiary-Client."):
                await send(message)
            return
        limit = body_limit(scope["path"])
        declared = headers.get(b"content-length")
        if declared is not None and (not declared.isdigit() or int(declared) > limit):
            for message in _too_large(limit):
                await send(message)
            return
        received = 0
        overflow = False

        async def counting_receive() -> dict:
            nonlocal received, overflow
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    overflow = True
                    raise BodyTooLarge
            return message

        started = False

        async def tracking_send(message: dict) -> None:
            nonlocal started
            # The framework turns the aborted read into an answer of its own (400); the caller gets the true one.
            if overflow:
                if message["type"] == "http.response.start" and not started:
                    started = True
                    for refusal in _too_large(limit):
                        await send(refusal)
                return
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, counting_receive, tracking_send)
        except BodyTooLarge:
            if not started:
                for message in _too_large(limit):
                    await send(message)


async def unhandled_error(request: Request, exc: Exception) -> JSONResponse:
    request_id = getattr(request.state, "request_id", None) or "-"
    if _database_busy(exc):
        # The database stayed busy past the wait (SQLite's busy timeout): a moment later it works. The browser gets
        # something to say and to retry instead of "went wrong".
        return JSONResponse(
            status_code=503,
            content={"detail": {"code": "busy", "message": "nexdiary is busy. Try again in a moment.",
                                "request_id": request_id}},
            headers={"X-Request-Id": request_id, "Retry-After": "2"},
        )
    return JSONResponse(
        status_code=500,
        content={
            "detail": {
                "code": "internal_error",
                "message": f"Something went wrong on the server. Request id: {request_id}",
                "request_id": request_id,
            }
        },
        headers={"X-Request-Id": request_id},
    )
