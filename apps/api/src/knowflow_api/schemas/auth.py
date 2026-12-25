from __future__ import annotations

import uuid
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, StringConstraints

from knowflow_api.models import WorkspaceRole
from knowflow_api.security.passwords import MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH


def _normalise_email(value: str) -> str:
    return value.strip().lower()


Email = Annotated[EmailStr, Field(max_length=320), AfterValidator(_normalise_email)]
NewPassword = Annotated[str, Field(min_length=MIN_PASSWORD_LENGTH, max_length=MAX_PASSWORD_LENGTH)]
# Login accepts any length up to the maximum: policy changes must not lock out existing users.
AnyPassword = Annotated[str, Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)]
DisplayName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Token = Annotated[str, StringConstraints(strip_whitespace=True, min_length=20, max_length=200)]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RegisterIn(_In):
    email: Email
    password: NewPassword
    display_name: DisplayName


class LoginIn(_In):
    email: Email
    password: AnyPassword


class TokenIn(_In):
    token: Token


class PasswordResetRequestIn(_In):
    email: Email


class PasswordResetConfirmIn(_In):
    token: Token
    new_password: NewPassword


class ProfileUpdateIn(_In):
    display_name: DisplayName


class PasswordChangeIn(_In):
    current_password: AnyPassword
    new_password: NewPassword


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    display_name: str
    email_verified: bool


class WorkspaceMembershipOut(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    role: WorkspaceRole


class SessionOut(BaseModel):
    user: UserOut
    workspaces: list[WorkspaceMembershipOut]
    csrf_token: str


class CsrfOut(BaseModel):
    csrf_token: str


class MessageOut(BaseModel):
    message: str
