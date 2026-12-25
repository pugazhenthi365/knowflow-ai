"""Session and CSRF cookies.

* Session: HttpOnly (JavaScript cannot read it), Secure in production, SameSite=Lax, Path=/,
  host-only; ``__Host-`` prefixed in production.
* CSRF: readable by our JavaScript (that is the point of double-submit), SameSite=Strict.
"""

from __future__ import annotations

from fastapi import Response

from knowflow_api.core.config import Settings
from knowflow_api.security.csrf import issue_csrf_token


def set_session_cookie(response: Response, settings: Settings, raw_token: str) -> None:
    response.set_cookie(
        settings.session_cookie_name,
        raw_token,
        max_age=settings.session_absolute_timeout_days * 24 * 3600,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def clear_session_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        settings.session_cookie_name, httponly=True, secure=settings.cookie_secure, samesite="lax", path="/"
    )


def set_csrf_cookie(response: Response, settings: Settings, session_token: str | None) -> str:
    """Issue a CSRF token bound to ``session_token`` (None = anonymous) and return it."""
    token = issue_csrf_token(settings.secret_key.get_secret_value(), session_token)
    response.set_cookie(
        settings.csrf_cookie_name,
        token,
        max_age=settings.session_absolute_timeout_days * 24 * 3600,
        httponly=False,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/",
    )
    return token
