"""Workspaces (tenants) and their members."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    false,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from knowflow_api.db.base import Base, CreatedAt, TimestampMixin, UuidPk
from knowflow_api.models._types import enum_column
from knowflow_api.models.enums import InvitationStatus, WorkspaceRole

if TYPE_CHECKING:
    from knowflow_api.models.identity import User


class Workspace(TimestampMixin, Base):
    """The tenant boundary: every document, collection and conversation belongs to one workspace."""

    __tablename__ = "workspaces"
    __table_args__ = (CheckConstraint("slug ~ '^[a-z0-9]([a-z0-9-]{0,62}[a-z0-9])?$'", name="slug_format"),)

    id: Mapped[UuidPk]
    name: Mapped[str] = mapped_column(String(120))
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    # Created from the bundled sample documents ("Try the demo").
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    memberships: Mapped[list[WorkspaceMembership]] = relationship(
        back_populates="workspace", cascade="all, delete-orphan", passive_deletes=True
    )


class WorkspaceMembership(Base):
    __tablename__ = "workspace_memberships"
    __table_args__ = (
        # Target of composite foreign keys that require "this user is a member of this workspace".
        UniqueConstraint("workspace_id", "user_id"),
    )

    id: Mapped[UuidPk]
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[WorkspaceRole] = mapped_column(enum_column(WorkspaceRole, "workspace_role"))
    created_at: Mapped[CreatedAt]

    workspace: Mapped[Workspace] = relationship(back_populates="memberships")
    user: Mapped[User] = relationship(back_populates="memberships")


class WorkspaceInvitation(TimestampMixin, Base):
    """An invitation for an email address to join a workspace.

    Accepting requires a signed-in user whose *verified* email equals ``email``, so the
    invitation itself carries no secret token.
    """

    __tablename__ = "workspace_invitations"
    __table_args__ = (
        CheckConstraint("email = lower(email)", name="email_lowercase"),
        CheckConstraint("role IN ('admin', 'member')", name="role_not_owner"),
        # At most one open invitation per address per workspace.
        Index(
            "uq_workspace_invitations_pending",
            "workspace_id",
            "email",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
        Index("ix_workspace_invitations_email_status", "email", "status"),
    )

    id: Mapped[UuidPk]
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    email: Mapped[str] = mapped_column(String(320))
    role: Mapped[WorkspaceRole] = mapped_column(enum_column(WorkspaceRole, "invitation_role"))
    status: Mapped[InvitationStatus] = mapped_column(
        enum_column(InvitationStatus, "invitation_status"),
        default=InvitationStatus.PENDING,
        server_default=InvitationStatus.PENDING.value,
    )
    invited_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    workspace: Mapped[Workspace] = relationship()
