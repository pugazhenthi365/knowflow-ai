"""Invitations addressed to the signed-in user (matched by verified email)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Response, status

from knowflow_api.api.deps import CurrentAuth, Meta, WorkspaceServiceDep
from knowflow_api.schemas.auth import WorkspaceMembershipOut
from knowflow_api.schemas.workspaces import InvitationWorkspace, MyInvitationOut, MyInvitationsOut

router = APIRouter(prefix="/invitations", tags=["invitations"])


@router.get("", response_model=MyInvitationsOut)
def my_invitations(auth: CurrentAuth, service: WorkspaceServiceDep) -> MyInvitationsOut:
    return MyInvitationsOut(
        email_verified=auth.user.email_verified_at is not None,
        invitations=[
            MyInvitationOut(
                id=i.id,
                workspace=InvitationWorkspace(id=w.id, name=w.name),
                role=i.role,
                invited_by=inviter,
                expires_at=i.expires_at,
            )
            for i, w, inviter in service.my_invitations(auth.user)
        ],
    )


@router.post("/{invitation_id}/accept", response_model=WorkspaceMembershipOut)
def accept(
    invitation_id: uuid.UUID, auth: CurrentAuth, service: WorkspaceServiceDep, meta: Meta
) -> WorkspaceMembershipOut:
    workspace, role = service.accept(auth.user, invitation_id, meta)
    return WorkspaceMembershipOut(id=workspace.id, name=workspace.name, slug=workspace.slug, role=role)


@router.post("/{invitation_id}/reject", status_code=status.HTTP_204_NO_CONTENT)
def reject(invitation_id: uuid.UUID, auth: CurrentAuth, service: WorkspaceServiceDep, meta: Meta) -> Response:
    service.reject(auth.user, invitation_id, meta)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
