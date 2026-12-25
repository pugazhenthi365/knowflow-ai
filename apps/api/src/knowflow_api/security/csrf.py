"""CSRF protection for cookie-authenticated requests.

Two independent checks run on every state-changing request (POST, PUT, PATCH, DELETE):

1. **Signed double-submit token.** The server sets a readable ``kf_csrf`` cookie whose value is
   ``<nonce>.<HMAC-SHA256(secret_key, nonce + "|" + binding)>``, where *binding* is the SHA-256
   of the current session cookie (or ``"anonymous"`` before login). JavaScript on our origin
   copies it into the ``X-CSRF-Token`` header. A cross-site page can make the browser *send*
   cookies but cannot *read* them, so it cannot produce the header. The signature stops a
   token planted by a sibling subdomain, and the binding makes a token useless for any other
   session: login and logout issue a new one.
2. **Origin check.** If the browser sends ``Origin`` (all modern browsers do on POST), it must
   be the web app or a configured CORS origin.

``SameSite=Lax`` cookies are a third layer.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

from starlette.types import ASGIApp, Receive, Scope, Send

from knowflow_api.core.config import Settings
from knowflow_api.core.errors import error_body
from knowflow_api.security.tokens import hash_token

CSRF_HEADER = "X-CSRF-Token"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})
_ANONYMOUS = "anonymous"


def _binding(session_token: str | None) -> str:
    return hash_token(session_token) if session_token else _ANONYMOUS


def _signature(secret: str, nonce: str, binding: str) -> str:
    return hmac.new(secret.encode(), f"{nonce}|{binding}".encode(), hashlib.sha256).hexdigest()


def issue_csrf_token(secret: str, session_token: str | None) -> str:
    nonce = secrets.token_urlsafe(18)
    return f"{nonce}.{_signature(secret, nonce, _binding(session_token))}"


def csrf_token_is_valid(secret: str, token: str, session_token: str | None) -> bool:
    nonce, _, signature = token.partition(".")
    if not nonce or not signature:
        return False
    expected = _signature(secret, nonce, _binding(session_token))
    return hmac.compare_digest(signature, expected)


def _cookies(scope: Scope) -> dict[str, str]:
    raw = next((v.decode("latin-1") for k, v in scope.get("headers", []) if k == b"cookie"), "")
    jar: dict[str, str] = {}
    for part in raw.split(";"):
        name, sep, value = part.strip().partition("=")
        if sep and name not in jar:
            jar[name] = value
    return jar


def _header(scope: Scope, name: bytes) -> str | None:
    return next((v.decode("latin-1") for k, v in scope.get("headers", []) if k == name), None)


class CsrfMiddleware:
    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.secret = settings.secret_key.get_secret_value()
        self.session_cookie = settings.session_cookie_name
        self.csrf_cookie = settings.csrf_cookie_name
        self.trusted_origins = settings.trusted_origins

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope.get("method", "GET") in SAFE_METHODS
            or not str(scope.get("path", "")).startswith("/api/")
        ):
            await self.app(scope, receive, send)
            return

        origin = _header(scope, b"origin")
        if origin is not None and origin.rstrip("/") not in self.trusted_origins:
            await self._reject(scope, receive, send, "Request origin is not allowed.")
            return

        cookies = _cookies(scope)
        cookie_token = cookies.get(self.csrf_cookie)
        header_token = _header(scope, CSRF_HEADER.lower().encode())
        if (
            not cookie_token
            or not header_token
            or not hmac.compare_digest(cookie_token, header_token)
            or not csrf_token_is_valid(self.secret, header_token, cookies.get(self.session_cookie))
        ):
            await self._reject(
                scope, receive, send, "Missing or invalid CSRF token. Refresh the page and try again."
            )
            return
        await self.app(scope, receive, send)

    @staticmethod
    async def _reject(scope: Scope, receive: Receive, send: Send, message: str) -> None:
        from fastapi.responses import JSONResponse

        response = JSONResponse(status_code=403, content=error_body("CSRF_FAILED", message))
        await response(scope, receive, send)
