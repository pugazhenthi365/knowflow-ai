"""Consistent API error responses.

Every error leaves the API in the same envelope::

    {"error": {"code": "NOT_FOUND", "message": "...", "request_id": "...", "details": [...]}}

Validation errors list the failing fields but never echo submitted values (they may be
passwords or document text). Unexpected exceptions are logged with a stack trace and
reported to the client only as a generic INTERNAL_ERROR.
"""

from __future__ import annotations

import logging
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from knowflow_api.core.request_context import get_request_id

logger = logging.getLogger("knowflow.errors")

_STATUS_CODES: dict[int, str] = {
    400: "BAD_REQUEST",
    401: "UNAUTHENTICATED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    413: "PAYLOAD_TOO_LARGE",
    415: "UNSUPPORTED_MEDIA_TYPE",
    422: "VALIDATION_ERROR",
    429: "RATE_LIMITED",
    503: "SERVICE_UNAVAILABLE",
}


class AppError(Exception):
    """An expected, client-facing error raised by services and routes."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: list[dict[str, Any]] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details
        self.headers = headers


def error_body(code: str, message: str, details: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message, "request_id": get_request_id()}
    if details:
        error["details"] = details
    return {"error": error}


def _json(status_code: int, body: dict[str, Any], headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse(status_code=status_code, content=body, headers=headers)


async def _app_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppError)
    headers = dict(exc.headers or {})
    retry_after = getattr(exc, "retry_after", None)
    if retry_after is not None:
        headers["Retry-After"] = str(retry_after)
    return _json(exc.status_code, error_body(exc.code, exc.message, exc.details), headers=headers or None)


async def _http_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    code = _STATUS_CODES.get(exc.status_code, "HTTP_ERROR")
    default_message = (
        HTTPStatus(exc.status_code).phrase if exc.status_code in HTTPStatus._value2member_map_ else ""
    )
    message = exc.detail if isinstance(exc.detail, str) and exc.detail else default_message
    if exc.status_code == 404:
        message = "The requested resource was not found."
    return _json(exc.status_code, error_body(code, message), headers=getattr(exc, "headers", None))


async def _validation_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    details = [
        {
            "field": ".".join(
                str(part) for part in err.get("loc", ()) if part not in ("body", "query", "path")
            ),
            "location": str(err.get("loc", ("",))[0]),
            "message": err.get("msg", "Invalid value"),
        }
        for err in exc.errors()
    ]
    return _json(422, error_body("VALIDATION_ERROR", "The request is invalid.", details))


async def _data_error(_: Request, exc: Exception) -> JSONResponse:
    """A value PostgreSQL cannot store, in practice a NUL character inside text."""
    logger.warning("Value rejected by the database", extra={"error_type": type(exc).__name__})
    return _json(
        422, error_body("VALIDATION_ERROR", "The request contains characters that cannot be stored.")
    )


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _app_error)
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(DataError, _data_error)


class UnhandledErrorMiddleware:
    """Turns unexpected exceptions into the standard 500 envelope.

    Starlette's own catch-all handler runs in its outermost middleware, outside the
    request-ID and security-header middleware, so its responses would lose both. This
    middleware sits inside them instead.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = False

        async def send_wrapper(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception as exc:
            logger.exception(
                "Unhandled error",
                extra={
                    "method": scope.get("method"),
                    "path": scope.get("path"),
                    "error_type": type(exc).__name__,
                },
            )
            if started:  # headers already sent; nothing sensible can be returned
                raise
            response = _json(500, error_body("INTERNAL_ERROR", "Something went wrong. Please try again."))
            await response(scope, receive, send)
