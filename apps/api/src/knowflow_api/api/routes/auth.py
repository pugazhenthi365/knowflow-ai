from __future__ import annotations

from fastapi import APIRouter, Request, Response, status

from knowflow_api.api.cookies import clear_session_cookie, set_csrf_cookie, set_session_cookie
from knowflow_api.api.deps import (
    AuthServiceDep,
    CurrentAuth,
    Meta,
    OptionalAuth,
    SettingsDep,
    WorkspaceServiceDep,
    session_token,
)
from knowflow_api.models import User
from knowflow_api.schemas.auth import (
    CsrfOut,
    LoginIn,
    MessageOut,
    PasswordChangeIn,
    PasswordResetConfirmIn,
    PasswordResetRequestIn,
    ProfileUpdateIn,
    RegisterIn,
    SessionOut,
    TokenIn,
    UserOut,
    WorkspaceMembershipOut,
)

router = APIRouter(prefix="/auth", tags=["auth"])

REGISTERED = MessageOut(
    message="If this email can be registered, we have created the account and sent a verification link. "
    "You can sign in now."
)
RESET_REQUESTED = MessageOut(
    message="If an account exists for this email, we have sent a password reset link."
)


def _user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        email_verified=user.email_verified_at is not None,
    )


def _session_out(user: User, workspaces: WorkspaceServiceDep, csrf_token: str) -> SessionOut:
    return SessionOut(
        user=_user_out(user),
        workspaces=[
            WorkspaceMembershipOut(id=w.id, name=w.name, slug=w.slug, role=role)
            for w, role, _ in workspaces.list_for_user(user)
        ],
        csrf_token=csrf_token,
    )


@router.get("/csrf", response_model=CsrfOut, summary="Issue a CSRF token (cookie + body)")
def csrf(request: Request, response: Response, settings: SettingsDep) -> CsrfOut:
    return CsrfOut(csrf_token=set_csrf_cookie(response, settings, session_token(request, settings)))


@router.post("/register", response_model=MessageOut, status_code=status.HTTP_202_ACCEPTED)
def register(body: RegisterIn, service: AuthServiceDep, meta: Meta) -> MessageOut:
    service.register(body.email, body.password, body.display_name, meta)
    return REGISTERED


@router.post("/login", response_model=SessionOut)
def login(
    body: LoginIn,
    response: Response,
    service: AuthServiceDep,
    workspaces: WorkspaceServiceDep,
    settings: SettingsDep,
    meta: Meta,
) -> SessionOut:
    raw, user = service.login(body.email, body.password, meta)
    set_session_cookie(response, settings, raw)
    # A new session gets a new CSRF token (bound to it); the pre-login token stops working.
    return _session_out(user, workspaces, set_csrf_cookie(response, settings, raw))


@router.get("/session", response_model=SessionOut, summary="The signed-in user and their workspaces")
def current_session(
    request: Request,
    response: Response,
    auth: CurrentAuth,
    workspaces: WorkspaceServiceDep,
    settings: SettingsDep,
) -> SessionOut:
    return _session_out(
        auth.user, workspaces, set_csrf_cookie(response, settings, session_token(request, settings))
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    response: Response, auth: OptionalAuth, service: AuthServiceDep, settings: SettingsDep, meta: Meta
) -> None:
    if auth is not None:
        service.logout(auth, meta)
    clear_session_cookie(response, settings)
    set_csrf_cookie(response, settings, None)


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT, summary="Sign out on every device")
def logout_all(
    response: Response, auth: CurrentAuth, service: AuthServiceDep, settings: SettingsDep, meta: Meta
) -> None:
    service.logout_everywhere(auth, meta)
    clear_session_cookie(response, settings)
    set_csrf_cookie(response, settings, None)


@router.post("/verify-email", response_model=MessageOut)
def verify_email(body: TokenIn, service: AuthServiceDep, meta: Meta) -> MessageOut:
    service.verify_email(body.token, meta)
    return MessageOut(message="Your email address is verified.")


@router.post("/verify-email/resend", response_model=MessageOut, status_code=status.HTTP_202_ACCEPTED)
def resend_verification(auth: CurrentAuth, service: AuthServiceDep, meta: Meta) -> MessageOut:
    service.resend_verification(auth.user, meta)
    return MessageOut(message="We have sent a new verification link.")


@router.post("/password-reset/request", response_model=MessageOut, status_code=status.HTTP_202_ACCEPTED)
def request_password_reset(body: PasswordResetRequestIn, service: AuthServiceDep, meta: Meta) -> MessageOut:
    service.request_password_reset(body.email, meta)
    return RESET_REQUESTED


@router.post("/password-reset/confirm", response_model=MessageOut)
def confirm_password_reset(
    body: PasswordResetConfirmIn,
    response: Response,
    service: AuthServiceDep,
    settings: SettingsDep,
    meta: Meta,
) -> MessageOut:
    service.reset_password(body.token, body.new_password, meta)
    # Every session of the account was revoked; this browser's cookie goes too.
    clear_session_cookie(response, settings)
    set_csrf_cookie(response, settings, None)
    return MessageOut(message="Your password has been changed. Please sign in with your new password.")


@router.patch("/profile", response_model=UserOut)
def update_profile(body: ProfileUpdateIn, auth: CurrentAuth, service: AuthServiceDep) -> UserOut:
    return _user_out(service.update_profile(auth, body.display_name))


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT, summary="Change password")
def change_password(body: PasswordChangeIn, auth: CurrentAuth, service: AuthServiceDep, meta: Meta) -> None:
    service.change_password(auth, body.current_password, body.new_password, meta)
