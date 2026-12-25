from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

from knowflow_api.models import InvitationStatus, WorkspaceRole
from knowflow_api.schemas.auth import Email

WorkspaceName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9]([a-z0-9-]{0,46}[a-z0-9])?$")]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WorkspaceCreateIn(_In):
    name: WorkspaceName
    slug: Slug | None = None


class WorkspaceUpdateIn(_In):
    name: WorkspaceName


class WorkspaceOut(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    role: WorkspaceRole
    member_count: int
    is_demo: bool = False
    created_at: datetime


class MemberOut(BaseModel):
    user_id: uuid.UUID
    email: str
    display_name: str
    role: WorkspaceRole
    joined_at: datetime


class RoleUpdateIn(_In):
    role: WorkspaceRole


class InvitationCreateIn(_In):
    email: Email
    # Owners cannot be invited directly; promote an existing member instead.
    role: Literal[WorkspaceRole.ADMIN, WorkspaceRole.MEMBER] = WorkspaceRole.MEMBER


class InvitationOut(BaseModel):
    id: uuid.UUID
    email: str
    role: WorkspaceRole
    status: InvitationStatus
    invited_by: str | None
    created_at: datetime
    expires_at: datetime


class InvitationWorkspace(BaseModel):
    id: uuid.UUID
    name: str


class MyInvitationOut(BaseModel):
    id: uuid.UUID
    workspace: InvitationWorkspace
    role: WorkspaceRole
    invited_by: str | None
    expires_at: datetime


class MyInvitationsOut(BaseModel):
    email_verified: bool
    invitations: list[MyInvitationOut]
