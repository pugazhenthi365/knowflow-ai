"""Accounts, sessions, email verification and password reset.

Enumeration resistance: registration, login and reset requests return the same response
(and do the same expensive work) whether or not the email has an account.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from knowflow_api.core.config import Settings
from knowflow_api.core.errors import AppError
from knowflow_api.email import templates
from knowflow_api.jobs.email import enqueue_email
from knowflow_api.models import AuthToken, AuthTokenPurpose, User, UserSession
from knowflow_api.security import rate_limit
from knowflow_api.security.passwords import Passwords
from knowflow_api.security.tokens import hash_token, new_token
from knowflow_api.services.audit import RequestMeta, record

logger = logging.getLogger("knowflow.auth")

VERIFY_EMAIL_TTL = timedelta(hours=24)
RESET_PASSWORD_TTL = timedelta(hours=1)
SESSION_TOUCH_INTERVAL = timedelta(minutes=5)


def invalid_credentials() -> AppError:
    return AppError(401, "INVALID_CREDENTIALS", "Invalid email or password.")


def invalid_token() -> AppError:
    return AppError(400, "INVALID_TOKEN", "This link is invalid or has expired. Please request a new one.")


@dataclass(frozen=True)
class AuthenticatedSession:
    session: UserSession
    user: User


def _now() -> datetime:
    return datetime.now(UTC)


class AuthService:
    def __init__(self, db: Session, settings: Settings, passwords: Passwords) -> None:
        self.db = db
        self.settings = settings
        self.passwords = passwords

    # ---------------------------------------------------------------- registration
    def register(self, email: str, password: str, display_name: str, meta: RequestMeta) -> None:
        rate_limit.hit(self.db, rate_limit.REGISTER_PER_IP, meta.ip)
        existing = self.db.scalar(select(User).where(User.email == email))
        if existing is not None:
            # Same response and similar cost as a new registration; tell the real owner instead.
            self.passwords.burn_time(password)
            enqueue_email(
                self.db,
                templates.account_exists(
                    email,
                    f"{self.settings.web_app_url}/login",
                    f"{self.settings.web_app_url}/forgot-password",
                ),
            )
            record(
                self.db,
                meta,
                "auth.register_existing_email",
                actor_id=existing.id,
                target_type="user",
                target_id=existing.id,
            )
            self.db.commit()
            return

        user = User(email=email, display_name=display_name, password_hash=self.passwords.hash(password))
        self.db.add(user)
        self.db.flush()
        self._send_verification(user)
        record(self.db, meta, "auth.registered", actor_id=user.id, target_type="user", target_id=user.id)
        self.db.commit()

    # ---------------------------------------------------------------- login / sessions
    def login(self, email: str, password: str, meta: RequestMeta) -> tuple[str, User]:
        rate_limit.hit(self.db, rate_limit.LOGIN_PER_IP, meta.ip)
        rate_limit.hit(self.db, rate_limit.LOGIN_PER_EMAIL, email)

        user = self.db.scalar(select(User).where(User.email == email))
        if user is None:
            self.passwords.burn_time(password)
            record(self.db, meta, "auth.login_failed", details={"reason": "unknown_email"})
            self.db.commit()
            raise invalid_credentials()
        if not self.passwords.verify(user.password_hash, password) or not user.is_active:
            reason = "wrong_password" if user.is_active else "inactive"
            record(
                self.db,
                meta,
                "auth.login_failed",
                actor_id=user.id,
                target_type="user",
                target_id=user.id,
                details={"reason": reason},
            )
            self.db.commit()
            raise invalid_credentials()

        if self.passwords.needs_rehash(user.password_hash):
            user.password_hash = self.passwords.hash(password)
        rate_limit.reset(self.db, rate_limit.LOGIN_PER_EMAIL, email)
        raw = self._create_session(user, meta)
        record(self.db, meta, "auth.login_succeeded", actor_id=user.id, target_type="user", target_id=user.id)
        self.db.commit()
        return raw, user

    def _create_session(self, user: User, meta: RequestMeta) -> str:
        raw, token_hash = new_token()
        now = _now()
        self.db.add(
            UserSession(
                user_id=user.id,
                token_hash=token_hash,
                last_seen_at=now,
                expires_at=now + timedelta(days=self.settings.session_absolute_timeout_days),
                ip_address=meta.ip,
                user_agent=(meta.user_agent or "")[:255] or None,
            )
        )
        return raw

    def resolve_session(self, raw_token: str | None) -> AuthenticatedSession | None:
        """The active session for a cookie value, or None. Enforces revocation, absolute and idle expiry."""
        if not raw_token:
            return None
        now = _now()
        row = self.db.execute(
            select(UserSession, User)
            .join(User, User.id == UserSession.user_id)
            .where(
                UserSession.token_hash == hash_token(raw_token),
                UserSession.revoked_at.is_(None),
                UserSession.expires_at > now,
                UserSession.last_seen_at
                > now - timedelta(minutes=self.settings.session_idle_timeout_minutes),
                User.is_active.is_(True),
            )
        ).first()
        if row is None:
            return None
        session, user = row
        if (
            session.last_seen_at < now - SESSION_TOUCH_INTERVAL
        ):  # sliding idle window, at most one write per 5 min
            session.last_seen_at = now
            self.db.commit()
        return AuthenticatedSession(session=session, user=user)

    def logout(self, auth: AuthenticatedSession, meta: RequestMeta) -> None:
        auth.session.revoked_at = _now()
        record(
            self.db,
            meta,
            "auth.logout",
            actor_id=auth.user.id,
            target_type="session",
            target_id=auth.session.id,
        )
        self.db.commit()

    def revoke_all_sessions(self, user_id: object, *, keep: object = None) -> int:
        statement = update(UserSession).where(
            UserSession.user_id == user_id, UserSession.revoked_at.is_(None)
        )
        if keep is not None:
            statement = statement.where(UserSession.id != keep)
        result = self.db.execute(statement.values(revoked_at=_now()))
        return int(getattr(result, "rowcount", 0) or 0)

    def logout_everywhere(self, auth: AuthenticatedSession, meta: RequestMeta) -> None:
        count = self.revoke_all_sessions(auth.user.id)
        record(
            self.db,
            meta,
            "auth.logout_all",
            actor_id=auth.user.id,
            target_type="user",
            target_id=auth.user.id,
            details={"sessions_revoked": count},
        )
        self.db.commit()

    # ---------------------------------------------------------------- account settings
    def update_profile(self, auth: AuthenticatedSession, display_name: str) -> User:
        auth.user.display_name = display_name
        self.db.commit()
        return auth.user

    def change_password(
        self, auth: AuthenticatedSession, current: str, new_password: str, meta: RequestMeta
    ) -> None:
        """Requires the current password, so an unattended browser is not enough. Signs out every
        other device; this session stays."""
        rate_limit.hit(self.db, rate_limit.PASSWORD_CHANGE_PER_USER, str(auth.user.id))
        if not self.passwords.verify(auth.user.password_hash, current):
            self.db.commit()  # keep the attempt counted
            raise AppError(400, "WRONG_PASSWORD", "Your current password is not correct.")
        auth.user.password_hash = self.passwords.hash(new_password)
        revoked = self.revoke_all_sessions(auth.user.id, keep=auth.session.id)
        record(
            self.db,
            meta,
            "auth.password_changed",
            actor_id=auth.user.id,
            target_type="user",
            target_id=auth.user.id,
            details={"sessions_revoked": revoked},
        )
        self.db.commit()

    # ---------------------------------------------------------------- email verification
    def _issue_token(self, user: User, purpose: AuthTokenPurpose, ttl: timedelta) -> str:
        # Only the newest token of each purpose is valid.
        self.db.execute(
            update(AuthToken)
            .where(AuthToken.user_id == user.id, AuthToken.purpose == purpose, AuthToken.used_at.is_(None))
            .values(used_at=_now())
        )
        raw, token_hash = new_token()
        self.db.add(
            AuthToken(user_id=user.id, purpose=purpose, token_hash=token_hash, expires_at=_now() + ttl)
        )
        return raw

    def _send_verification(self, user: User) -> None:
        raw = self._issue_token(user, AuthTokenPurpose.VERIFY_EMAIL, VERIFY_EMAIL_TTL)
        url = f"{self.settings.web_app_url}/verify-email?token={raw}"
        enqueue_email(self.db, templates.verify_email(user.email, user.display_name, url))

    def resend_verification(self, user: User, meta: RequestMeta) -> None:
        if user.email_verified_at is not None:
            raise AppError(409, "ALREADY_VERIFIED", "Your email address is already verified.")
        rate_limit.hit(self.db, rate_limit.VERIFY_RESEND_PER_USER, str(user.id))
        self._send_verification(user)
        record(
            self.db, meta, "auth.verification_resent", actor_id=user.id, target_type="user", target_id=user.id
        )
        self.db.commit()

    def _consume(self, raw: str, purpose: AuthTokenPurpose) -> AuthToken:
        token = self.db.scalar(
            select(AuthToken)
            .where(AuthToken.token_hash == hash_token(raw), AuthToken.purpose == purpose)
            .with_for_update()
        )
        if token is None or token.used_at is not None or token.expires_at <= _now():
            raise invalid_token()
        token.used_at = _now()
        return token

    def verify_email(self, raw: str, meta: RequestMeta) -> None:
        token = self._consume(raw, AuthTokenPurpose.VERIFY_EMAIL)
        user = self.db.get(User, token.user_id)
        assert user is not None
        if user.email_verified_at is None:
            user.email_verified_at = _now()
        record(self.db, meta, "auth.email_verified", actor_id=user.id, target_type="user", target_id=user.id)
        self.db.commit()

    # ---------------------------------------------------------------- password reset
    def request_password_reset(self, email: str, meta: RequestMeta) -> None:
        rate_limit.hit(self.db, rate_limit.RESET_PER_IP, meta.ip)
        rate_limit.hit(self.db, rate_limit.RESET_PER_EMAIL, email)
        user = self.db.scalar(select(User).where(User.email == email, User.is_active.is_(True)))
        if user is not None:
            raw = self._issue_token(user, AuthTokenPurpose.RESET_PASSWORD, RESET_PASSWORD_TTL)
            url = f"{self.settings.web_app_url}/reset-password?token={raw}"
            enqueue_email(self.db, templates.password_reset(user.email, url))
            record(
                self.db,
                meta,
                "auth.password_reset_requested",
                actor_id=user.id,
                target_type="user",
                target_id=user.id,
            )
        self.db.commit()

    def reset_password(self, raw: str, new_password: str, meta: RequestMeta) -> None:
        token = self._consume(raw, AuthTokenPurpose.RESET_PASSWORD)
        user = self.db.get(User, token.user_id)
        assert user is not None
        user.password_hash = self.passwords.hash(new_password)
        if user.email_verified_at is None:  # the reset link proved control of the mailbox
            user.email_verified_at = _now()
        revoked = self.revoke_all_sessions(user.id)
        record(
            self.db,
            meta,
            "auth.password_reset_completed",
            actor_id=user.id,
            target_type="user",
            target_id=user.id,
            details={"sessions_revoked": revoked},
        )
        self.db.commit()
