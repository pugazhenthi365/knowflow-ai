from __future__ import annotations

import uuid

from fastapi import APIRouter, Response, status

from knowflow_api.api.deps import CurrentAuth, Meta, WorkspaceCtx, WorkspaceServiceDep
from knowflow_api.schemas.workspaces import (
    InvitationCreateIn,
    InvitationOut,
    MemberOut,
    RoleUpdateIn,
    WorkspaceCreateIn,
    WorkspaceOut,
    WorkspaceUpdateIn,
)

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


@router.get("", response_model=list[WorkspaceOut], summary="Workspaces the caller belongs to")
def list_workspaces(auth: CurrentAuth, service: WorkspaceServiceDep) -> list[WorkspaceOut]:
    return [
        WorkspaceOut(
            id=w.id,
            name=w.name,
            slug=w.slug,
            role=role,
            member_count=n,
            is_demo=w.is_demo,
            created_at=w.created_at,
        )
        for w, role, n in service.list_for_user(auth.user)
    ]


@router.post("", response_model=WorkspaceOut, status_code=status.HTTP_201_CREATED)
def create_workspace(
    body: WorkspaceCreateIn, auth: CurrentAuth, service: WorkspaceServiceDep, meta: Meta
) -> WorkspaceOut:
    w = service.create(auth.user, body.name, body.slug, meta)
    return WorkspaceOut(
        id=w.id, name=w.name, slug=w.slug, role="owner", member_count=1, created_at=w.created_at
    )


@router.get("/{workspace_id}", response_model=WorkspaceOut)
def get_workspace(ctx: WorkspaceCtx, service: WorkspaceServiceDep) -> WorkspaceOut:
    w = ctx.workspace
    return WorkspaceOut(
        id=w.id,
        name=w.name,
        slug=w.slug,
        role=ctx.role,
        member_count=service.member_count(w.id),
        is_demo=w.is_demo,
        created_at=w.created_at,
    )


@router.patch("/{workspace_id}", response_model=WorkspaceOut, summary="Rename (admin or owner)")
def update_workspace(
    body: WorkspaceUpdateIn, ctx: WorkspaceCtx, service: WorkspaceServiceDep, meta: Meta
) -> WorkspaceOut:
    w = service.rename(ctx, body.name, meta)
    return WorkspaceOut(
        id=w.id,
        name=w.name,
        slug=w.slug,
        role=ctx.role,
        member_count=service.member_count(w.id),
        is_demo=w.is_demo,
        created_at=w.created_at,
    )


@router.delete("/{workspace_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete (owner only)")
def delete_workspace(ctx: WorkspaceCtx, service: WorkspaceServiceDep, meta: Meta) -> Response:
    service.delete(ctx, meta)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{workspace_id}/members", response_model=list[MemberOut])
def list_members(ctx: WorkspaceCtx, service: WorkspaceServiceDep) -> list[MemberOut]:
    return [
        MemberOut(
            user_id=u.id, email=u.email, display_name=u.display_name, role=m.role, joined_at=m.created_at
        )
        for m, u in service.members(ctx)
    ]


@router.patch(
    "/{workspace_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Change a member's role",
)
def change_role(
    user_id: uuid.UUID, body: RoleUpdateIn, ctx: WorkspaceCtx, service: WorkspaceServiceDep, meta: Meta
) -> Response:
    service.change_role(ctx, user_id, body.role, meta)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/{workspace_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a member, or leave when user_id is yourself",
)
def remove_member(
    user_id: uuid.UUID, ctx: WorkspaceCtx, service: WorkspaceServiceDep, meta: Meta
) -> Response:
    service.remove(ctx, user_id, meta)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{workspace_id}/invitations", response_model=list[InvitationOut], summary="Pending invitations")
def list_invitations(ctx: WorkspaceCtx, service: WorkspaceServiceDep) -> list[InvitationOut]:
    return [
        InvitationOut(
            id=i.id,
            email=i.email,
            role=i.role,
            status=i.status,
            invited_by=inviter,
            created_at=i.created_at,
            expires_at=i.expires_at,
        )
        for i, inviter in service.invitations(ctx)
    ]


@router.post("/{workspace_id}/invitations", response_model=InvitationOut, status_code=status.HTTP_201_CREATED)
def invite(
    body: InvitationCreateIn, ctx: WorkspaceCtx, service: WorkspaceServiceDep, meta: Meta
) -> InvitationOut:
    i = service.invite(ctx, body.email, body.role, meta)
    return InvitationOut(
        id=i.id,
        email=i.email,
        role=i.role,
        status=i.status,
        invited_by=ctx.user.display_name,
        created_at=i.created_at,
        expires_at=i.expires_at,
    )


@router.delete("/{workspace_id}/invitations/{invitation_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_invitation(
    invitation_id: uuid.UUID, ctx: WorkspaceCtx, service: WorkspaceServiceDep, meta: Meta
) -> Response:
    service.revoke_invitation(ctx, invitation_id, meta)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
