"""Workspaces, memberships, roles and invitations.

Role rules (rank: owner > admin > member):

* Any member can view the workspace and its member list, and can leave it.
* Admins and owners can rename the workspace, invite people (as member or admin), revoke
  invitations, and change roles or remove people who are not owners.
* Only owners can delete the workspace, grant the owner role, or change or remove an owner.
* A workspace always keeps at least one owner. Owner rows are locked (``FOR UPDATE``) while
  this is checked, so two concurrent demotions cannot both succeed.
"""

from __future__ import annotations

import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from knowflow_api.core.config import Settings
from knowflow_api.core.errors import AppError
from knowflow_api.email import templates
from knowflow_api.jobs.documents import enqueue_file_deletion
from knowflow_api.jobs.email import enqueue_email
from knowflow_api.models import (
    Document,
    InvitationStatus,
    User,
    Workspace,
    WorkspaceInvitation,
    WorkspaceMembership,
    WorkspaceRole,
)
from knowflow_api.security import rate_limit
from knowflow_api.services.audit import RequestMeta, record

INVITATION_TTL = timedelta(days=7)
RANK = {WorkspaceRole.MEMBER: 1, WorkspaceRole.ADMIN: 2, WorkspaceRole.OWNER: 3}


def _now() -> datetime:
    return datetime.now(UTC)


def not_found() -> AppError:
    # The same answer whether the workspace does not exist or the caller is not a member,
    # so IDs cannot be probed.
    return AppError(404, "WORKSPACE_NOT_FOUND", "Workspace not found.")


def forbidden(message: str = "You do not have permission to do this in this workspace.") -> AppError:
    return AppError(403, "FORBIDDEN", message)


@dataclass(frozen=True)
class WorkspaceContext:
    """The authenticated user's membership in the workspace named by the request path."""

    workspace: Workspace
    membership: WorkspaceMembership
    user: User

    @property
    def role(self) -> WorkspaceRole:
        return self.membership.role

    def require(self, minimum: WorkspaceRole) -> None:
        if RANK[self.role] < RANK[minimum]:
            raise forbidden()


def load_context(db: Session, workspace_id: uuid.UUID, user: User) -> WorkspaceContext:
    row = db.execute(
        select(Workspace, WorkspaceMembership)
        .join(WorkspaceMembership, WorkspaceMembership.workspace_id == Workspace.id)
        .where(Workspace.id == workspace_id, WorkspaceMembership.user_id == user.id)
    ).first()
    if row is None:
        raise not_found()
    workspace, membership = row
    return WorkspaceContext(workspace=workspace, membership=membership, user=user)


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40].strip("-")
    return slug or "workspace"


class WorkspaceService:
    def __init__(self, db: Session, settings: Settings) -> None:
        self.db = db
        self.settings = settings

    # ---------------------------------------------------------------- workspaces
    def list_for_user(self, user: User) -> list[tuple[Workspace, WorkspaceRole, int]]:
        counts = (
            select(WorkspaceMembership.workspace_id, func.count().label("n"))
            .group_by(WorkspaceMembership.workspace_id)
            .subquery()
        )
        rows = self.db.execute(
            select(Workspace, WorkspaceMembership.role, counts.c.n)
            .join(WorkspaceMembership, WorkspaceMembership.workspace_id == Workspace.id)
            .join(counts, counts.c.workspace_id == Workspace.id)
            .where(WorkspaceMembership.user_id == user.id)
            .order_by(func.lower(Workspace.name))
        ).all()
        return [(w, role, int(n)) for w, role, n in rows]

    def member_count(self, workspace_id: uuid.UUID) -> int:
        return int(
            self.db.scalar(select(func.count()).where(WorkspaceMembership.workspace_id == workspace_id)) or 0
        )

    def create(
        self, user: User, name: str, slug: str | None, meta: RequestMeta, *, is_demo: bool = False
    ) -> Workspace:
        base = slug or slugify(name)
        for attempt in range(5):
            candidate = base if attempt == 0 else f"{base[:40]}-{secrets.token_hex(3)}"
            workspace = Workspace(name=name, slug=candidate, created_by_id=user.id, is_demo=is_demo)
            try:
                with self.db.begin_nested():
                    self.db.add(workspace)
                    self.db.flush()
            except IntegrityError:
                if slug is not None:
                    raise AppError(409, "SLUG_TAKEN", "That workspace address is already taken.") from None
                continue
            self.db.add(
                WorkspaceMembership(workspace_id=workspace.id, user_id=user.id, role=WorkspaceRole.OWNER)
            )
            record(
                self.db,
                meta,
                "workspace.created",
                actor_id=user.id,
                workspace_id=workspace.id,
                target_type="workspace",
                target_id=workspace.id,
                details={"name": name},
            )
            self.db.commit()
            return workspace
        raise AppError(409, "SLUG_TAKEN", "Could not find a free workspace address. Try another name.")

    def rename(self, ctx: WorkspaceContext, name: str, meta: RequestMeta) -> Workspace:
        ctx.require(WorkspaceRole.ADMIN)
        old = ctx.workspace.name
        ctx.workspace.name = name
        record(
            self.db,
            meta,
            "workspace.updated",
            actor_id=ctx.user.id,
            workspace_id=ctx.workspace.id,
            target_type="workspace",
            target_id=ctx.workspace.id,
            details={"old_name": old, "new_name": name},
        )
        self.db.commit()
        return ctx.workspace

    def delete(self, ctx: WorkspaceContext, meta: RequestMeta) -> None:
        ctx.require(WorkspaceRole.OWNER)
        # Written first; the foreign key keeps the event (workspace_id becomes NULL) after deletion.
        record(
            self.db,
            meta,
            "workspace.deleted",
            actor_id=ctx.user.id,
            workspace_id=ctx.workspace.id,
            target_type="workspace",
            target_id=ctx.workspace.id,
            details={"name": ctx.workspace.name, "slug": ctx.workspace.slug},
        )
        documents = self.db.scalars(select(Document.id).where(Document.workspace_id == ctx.workspace.id))
        enqueue_file_deletion(self.db, [f"{ctx.workspace.id}/{document_id}" for document_id in documents])
        self.db.flush()
        self.db.delete(ctx.workspace)
        self.db.commit()

    # ---------------------------------------------------------------- members
    def members(self, ctx: WorkspaceContext) -> list[tuple[WorkspaceMembership, User]]:
        rows = self.db.execute(
            select(WorkspaceMembership, User)
            .join(User, User.id == WorkspaceMembership.user_id)
            .where(WorkspaceMembership.workspace_id == ctx.workspace.id)
            .order_by(WorkspaceMembership.created_at)
        ).all()
        return [(m, u) for m, u in rows]

    def _target(self, ctx: WorkspaceContext, user_id: uuid.UUID) -> WorkspaceMembership:
        target = self.db.scalar(
            select(WorkspaceMembership)
            .where(
                WorkspaceMembership.workspace_id == ctx.workspace.id, WorkspaceMembership.user_id == user_id
            )
            .with_for_update()
        )
        if target is None:
            raise AppError(404, "MEMBER_NOT_FOUND", "That person is not a member of this workspace.")
        return target

    def _lock_owners(self, workspace_id: uuid.UUID) -> list[uuid.UUID]:
        """Lock the owner rows first, always in the same order, so concurrent role changes and
        removals serialise instead of deadlocking, and the last-owner check cannot race."""
        return list(
            self.db.scalars(
                select(WorkspaceMembership.user_id)
                .where(
                    WorkspaceMembership.workspace_id == workspace_id,
                    WorkspaceMembership.role == WorkspaceRole.OWNER,
                )
                .order_by(WorkspaceMembership.id)
                .with_for_update()
            ).all()
        )

    def _lock_actor_role(self, ctx: WorkspaceContext) -> WorkspaceRole:
        """Re-read the caller's role under a row lock. The role in ``ctx`` was read before the
        locks were taken and may be stale if someone changed it concurrently."""
        role = self.db.scalar(
            select(WorkspaceMembership.role)
            .where(
                WorkspaceMembership.workspace_id == ctx.workspace.id,
                WorkspaceMembership.user_id == ctx.user.id,
            )
            .with_for_update()
        )
        if role is None:
            raise not_found()
        return role

    @staticmethod
    def _ensure_other_owner(owners: list[uuid.UUID], leaving_user_id: uuid.UUID) -> None:
        if not any(uid != leaving_user_id for uid in owners):
            raise AppError(
                409, "LAST_OWNER", "A workspace needs at least one owner. Make someone else an owner first."
            )

    def change_role(
        self, ctx: WorkspaceContext, user_id: uuid.UUID, role: WorkspaceRole, meta: RequestMeta
    ) -> None:
        ctx.require(WorkspaceRole.ADMIN)
        owners = self._lock_owners(ctx.workspace.id)
        actor_role = self._lock_actor_role(ctx)
        if RANK[actor_role] < RANK[WorkspaceRole.ADMIN]:
            raise forbidden()
        target = self._target(ctx, user_id)
        if target.role == role:
            self.db.rollback()
            return
        if (
            role == WorkspaceRole.OWNER or target.role == WorkspaceRole.OWNER
        ) and actor_role != WorkspaceRole.OWNER:
            raise forbidden("Only owners can grant or change the owner role.")
        if target.role == WorkspaceRole.OWNER:
            self._ensure_other_owner(owners, target.user_id)
        old = target.role
        target.role = role
        record(
            self.db,
            meta,
            "member.role_changed",
            actor_id=ctx.user.id,
            workspace_id=ctx.workspace.id,
            target_type="user",
            target_id=user_id,
            details={"old_role": old.value, "new_role": role.value},
        )
        self.db.commit()

    def remove(self, ctx: WorkspaceContext, user_id: uuid.UUID, meta: RequestMeta) -> None:
        leaving = user_id == ctx.user.id
        if not leaving:
            ctx.require(WorkspaceRole.ADMIN)
        owners = self._lock_owners(ctx.workspace.id)
        actor_role = self._lock_actor_role(ctx)
        if not leaving and RANK[actor_role] < RANK[WorkspaceRole.ADMIN]:
            raise forbidden()
        target = self._target(ctx, user_id)
        if target.role == WorkspaceRole.OWNER:
            if not leaving and actor_role != WorkspaceRole.OWNER:
                raise forbidden("Only owners can remove an owner.")
            self._ensure_other_owner(owners, target.user_id)
        self.db.delete(target)
        record(
            self.db,
            meta,
            "member.left" if leaving else "member.removed",
            actor_id=ctx.user.id,
            workspace_id=ctx.workspace.id,
            target_type="user",
            target_id=user_id,
            details={"role": target.role.value},
        )
        self.db.commit()

    # ---------------------------------------------------------------- invitations (admin side)
    def invitations(self, ctx: WorkspaceContext) -> list[tuple[WorkspaceInvitation, str | None]]:
        ctx.require(WorkspaceRole.ADMIN)
        rows = self.db.execute(
            select(WorkspaceInvitation, User.display_name)
            .outerjoin(User, User.id == WorkspaceInvitation.invited_by_id)
            .where(
                WorkspaceInvitation.workspace_id == ctx.workspace.id,
                WorkspaceInvitation.status == InvitationStatus.PENDING,
                WorkspaceInvitation.expires_at > _now(),
            )
            .order_by(WorkspaceInvitation.created_at.desc())
        ).all()
        return [(i, inviter) for i, inviter in rows]

    def invite(
        self, ctx: WorkspaceContext, email: str, role: WorkspaceRole, meta: RequestMeta
    ) -> WorkspaceInvitation:
        ctx.require(WorkspaceRole.ADMIN)
        rate_limit.hit(self.db, rate_limit.INVITE_PER_WORKSPACE, str(ctx.workspace.id))
        already_member = self.db.scalar(
            select(WorkspaceMembership.id)
            .join(User, User.id == WorkspaceMembership.user_id)
            .where(WorkspaceMembership.workspace_id == ctx.workspace.id, User.email == email)
        )
        if already_member is not None:
            raise AppError(409, "ALREADY_MEMBER", "That person is already a member of this workspace.")

        invitation = self.db.scalar(
            select(WorkspaceInvitation)
            .where(
                WorkspaceInvitation.workspace_id == ctx.workspace.id,
                WorkspaceInvitation.email == email,
                WorkspaceInvitation.status == InvitationStatus.PENDING,
            )
            .with_for_update()
        )
        action = "invitation.resent" if invitation is not None else "invitation.created"
        if invitation is None:
            invitation = WorkspaceInvitation(
                workspace_id=ctx.workspace.id,
                email=email,
                role=role,
                invited_by_id=ctx.user.id,
                expires_at=_now() + INVITATION_TTL,
            )
            self.db.add(invitation)
        else:  # re-inviting refreshes the role, inviter and expiry and sends the email again
            invitation.role = role
            invitation.invited_by_id = ctx.user.id
            invitation.expires_at = _now() + INVITATION_TTL
        self.db.flush()
        enqueue_email(
            self.db,
            templates.invitation(
                email,
                ctx.user.display_name,
                ctx.workspace.name,
                role.value,
                f"{self.settings.web_app_url}/invitations",
            ),
            workspace_id=ctx.workspace.id,
        )
        record(
            self.db,
            meta,
            action,
            actor_id=ctx.user.id,
            workspace_id=ctx.workspace.id,
            target_type="invitation",
            target_id=invitation.id,
            details={"email": email, "role": role.value},
        )
        self.db.commit()
        return invitation

    def revoke_invitation(self, ctx: WorkspaceContext, invitation_id: uuid.UUID, meta: RequestMeta) -> None:
        ctx.require(WorkspaceRole.ADMIN)
        invitation = self.db.scalar(
            select(WorkspaceInvitation)
            .where(
                WorkspaceInvitation.id == invitation_id,
                WorkspaceInvitation.workspace_id == ctx.workspace.id,
                WorkspaceInvitation.status == InvitationStatus.PENDING,
            )
            .with_for_update()
        )
        if invitation is None:
            raise AppError(404, "INVITATION_NOT_FOUND", "Invitation not found.")
        invitation.status = InvitationStatus.REVOKED
        invitation.responded_at = _now()
        record(
            self.db,
            meta,
            "invitation.revoked",
            actor_id=ctx.user.id,
            workspace_id=ctx.workspace.id,
            target_type="invitation",
            target_id=invitation.id,
            details={"email": invitation.email},
        )
        self.db.commit()

    # ---------------------------------------------------------------- invitations (invitee side)
    def my_invitations(self, user: User) -> list[tuple[WorkspaceInvitation, Workspace, str | None]]:
        if user.email_verified_at is None:
            return []
        rows = self.db.execute(
            select(WorkspaceInvitation, Workspace, User.display_name)
            .join(Workspace, Workspace.id == WorkspaceInvitation.workspace_id)
            .outerjoin(User, User.id == WorkspaceInvitation.invited_by_id)
            .where(
                WorkspaceInvitation.email == user.email,
                WorkspaceInvitation.status == InvitationStatus.PENDING,
                WorkspaceInvitation.expires_at > _now(),
            )
            .order_by(WorkspaceInvitation.created_at.desc())
        ).all()
        return [(i, w, inviter) for i, w, inviter in rows]

    def _my_pending(self, user: User, invitation_id: uuid.UUID) -> WorkspaceInvitation:
        if user.email_verified_at is None:
            raise AppError(
                403, "EMAIL_NOT_VERIFIED", "Verify your email address before responding to invitations."
            )
        invitation = self.db.scalar(
            select(WorkspaceInvitation)
            .where(WorkspaceInvitation.id == invitation_id, WorkspaceInvitation.email == user.email)
            .with_for_update()
        )
        # Another person's invitation looks exactly like a missing one.
        if invitation is None or invitation.status != InvitationStatus.PENDING:
            raise AppError(404, "INVITATION_NOT_FOUND", "Invitation not found.")
        if invitation.expires_at <= _now():
            raise AppError(410, "INVITATION_EXPIRED", "This invitation has expired. Ask for a new one.")
        return invitation

    def accept(
        self, user: User, invitation_id: uuid.UUID, meta: RequestMeta
    ) -> tuple[Workspace, WorkspaceRole]:
        invitation = self._my_pending(user, invitation_id)
        existing = self.db.scalar(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == invitation.workspace_id,
                WorkspaceMembership.user_id == user.id,
            )
        )
        if existing is None:
            self.db.add(
                WorkspaceMembership(
                    workspace_id=invitation.workspace_id, user_id=user.id, role=invitation.role
                )
            )
            role = invitation.role
        else:  # never change the role of someone who joined another way
            role = existing.role
        invitation.status = InvitationStatus.ACCEPTED
        invitation.responded_at = _now()
        record(
            self.db,
            meta,
            "invitation.accepted",
            actor_id=user.id,
            workspace_id=invitation.workspace_id,
            target_type="invitation",
            target_id=invitation.id,
            details={"role": invitation.role.value},
        )
        self.db.commit()
        workspace = self.db.get(Workspace, invitation.workspace_id)
        assert workspace is not None
        return workspace, role

    def reject(self, user: User, invitation_id: uuid.UUID, meta: RequestMeta) -> None:
        invitation = self._my_pending(user, invitation_id)
        invitation.status = InvitationStatus.REJECTED
        invitation.responded_at = _now()
        record(
            self.db,
            meta,
            "invitation.rejected",
            actor_id=user.id,
            workspace_id=invitation.workspace_id,
            target_type="invitation",
            target_id=invitation.id,
        )
        self.db.commit()
