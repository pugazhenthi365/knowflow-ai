"""HTTP middleware: request IDs, access logging, security headers and body limits.

Implemented as plain ASGI middleware (not BaseHTTPMiddleware) so they add no task/stream
overhead and also wrap responses produced by exception handlers.
"""

from __future__ import annotations

import contextlib
import logging
import re
import time
from collections.abc import MutableMapping
from typing import Any

from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from knowflow_api.core.errors import error_body
from knowflow_api.core.request_context import (
    REQUEST_ID_HEADER,
    accept_or_generate,
    reset_request_id,
    set_request_id,
)

access_logger = logging.getLogger("knowflow.access")

# Interactive API docs (development only) need scripts and styles; everything else is JSON.
_DOCS_PATHS = ("/api/docs", "/api/openapi.json", "/api/redoc")


def _header(scope: Scope, name: bytes) -> str | None:
    for key, value in scope.get("headers", []):
        if key == name:
            return str(value.decode("latin-1"))
    return None


class RequestIdMiddleware:
    """Assigns a request ID, exposes it as X-Request-ID and writes one access log line."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = accept_or_generate(_header(scope, REQUEST_ID_HEADER.lower().encode()))
        token = set_request_id(request_id)
        started = time.perf_counter()
        status_holder: MutableMapping[str, Any] = {"status": 500}

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                status_holder["status"] = message["status"]
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            # Path only: query strings can contain tokens and are never logged.
            access_logger.info(
                "request",
                extra={
                    "method": scope.get("method"),
                    "path": scope.get("path"),
                    "status": status_holder["status"],
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                },
            )
            reset_request_id(token)


class SecurityHeadersMiddleware:
    """Conservative security headers for a JSON API."""

    def __init__(self, app: ASGIApp, *, hsts: bool) -> None:
        self.app = app
        self.hsts = hsts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        is_docs = str(scope.get("path", "")).startswith(_DOCS_PATHS)

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("X-Content-Type-Options", "nosniff")
                headers.setdefault("X-Frame-Options", "DENY")
                headers.setdefault("Referrer-Policy", "no-referrer")
                headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
                headers.setdefault("Cross-Origin-Resource-Policy", "same-site")
                headers.setdefault(
                    "Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()"
                )
                if not is_docs:
                    headers.setdefault(
                        "Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'"
                    )
                    headers.setdefault("Cache-Control", "no-store")
                if self.hsts:
                    headers.setdefault("Strict-Transport-Security", "max-age=63072000; includeSubDomains")
            await send(message)

        await self.app(scope, receive, send_wrapper)


JSON_BODY_LIMIT = 256 * 1024
_MULTIPART_OVERHEAD = 64 * 1024
_UPLOAD_PATH = re.compile(r"/api/workspaces/[^/]+/collections/[^/]+/documents")


class _BodyTooLarge(Exception):
    pass


class BodyLimitMiddleware:
    """Stops reading a request body once it exceeds the limit for its route.

    ``Content-Length`` is checked first, but it can be absent or wrong, so the bytes are counted
    too. Without this, the multipart parser would write any amount of data to disk before the
    upload handler could object.
    """

    def __init__(self, app: ASGIApp, *, upload_limit: int) -> None:
        self.app = app
        self.upload_limit = upload_limit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        is_upload = _UPLOAD_PATH.fullmatch(str(scope.get("path", ""))) is not None
        limit = self.upload_limit + _MULTIPART_OVERHEAD if is_upload else JSON_BODY_LIMIT
        declared = _header(scope, b"content-length")
        if declared is not None and declared.isdigit() and int(declared) > limit:
            await self._reject(scope, receive, send)
            return
        received = 0

        async def counted() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise _BodyTooLarge
            return message

        async def held_back(message: Message) -> None:
            if received <= limit:
                await send(message)

        with contextlib.suppress(_BodyTooLarge):
            await self.app(scope, counted, held_back)
        # Frameworks may turn the exception into their own response; that one was held back above.
        if received > limit:
            await self._reject(scope, receive, send)

    @staticmethod
    async def _reject(scope: Scope, receive: Receive, send: Send) -> None:
        body = error_body("PAYLOAD_TOO_LARGE", "The request is too large.")
        await JSONResponse(status_code=413, content=body)(scope, receive, send)
