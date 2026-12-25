"""FastAPI dependencies shared by routes: settings, request metadata, the authenticated user and
the caller's membership in the workspace named in the URL."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import Depends, Path, Request
from sqlalchemy.orm import Session

from knowflow_api.ai.service import AiService
from knowflow_api.core.config import Settings
from knowflow_api.core.errors import AppError
from knowflow_api.core.request_context import get_request_id
from knowflow_api.db.session import get_db
from knowflow_api.security.client_ip import client_ip
from knowflow_api.security.passwords import Passwords
from knowflow_api.services.audit import RequestMeta
from knowflow_api.services.auth import AuthenticatedSession, AuthService
from knowflow_api.services.chat import ChatService
from knowflow_api.services.collections import CollectionService
from knowflow_api.services.documents import DocumentService
from knowflow_api.services.workspaces import WorkspaceContext, WorkspaceService, load_context
from knowflow_api.storage.base import Storage

DbSession = Annotated[Session, Depends(get_db)]


def get_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


SettingsDep = Annotated[Settings, Depends(get_settings)]


def get_request_meta(request: Request, settings: SettingsDep) -> RequestMeta:
    return RequestMeta(
        ip=client_ip(request, settings.trusted_proxy_hops),
        user_agent=request.headers.get("user-agent"),
        request_id=get_request_id(),
    )


Meta = Annotated[RequestMeta, Depends(get_request_meta)]


def get_auth_service(request: Request, db: DbSession, settings: SettingsDep) -> AuthService:
    passwords: Passwords = request.app.state.passwords
    return AuthService(db, settings, passwords)


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]


def get_workspace_service(db: DbSession, settings: SettingsDep) -> WorkspaceService:
    return WorkspaceService(db, settings)


WorkspaceServiceDep = Annotated[WorkspaceService, Depends(get_workspace_service)]


def session_token(request: Request, settings: SettingsDep) -> str | None:
    return request.cookies.get(settings.session_cookie_name)


def get_optional_auth(
    request: Request, service: AuthServiceDep, settings: SettingsDep
) -> AuthenticatedSession | None:
    return service.resolve_session(session_token(request, settings))


def get_auth(
    auth: Annotated[AuthenticatedSession | None, Depends(get_optional_auth)],
) -> AuthenticatedSession:
    if auth is None:
        raise AppError(401, "UNAUTHENTICATED", "Please sign in.")
    return auth


OptionalAuth = Annotated[AuthenticatedSession | None, Depends(get_optional_auth)]
CurrentAuth = Annotated[AuthenticatedSession, Depends(get_auth)]


def get_workspace_context(
    workspace_id: Annotated[uuid.UUID, Path(description="Workspace ID; access requires membership")],
    auth: CurrentAuth,
    db: DbSession,
) -> WorkspaceContext:
    """Every workspace route resolves the caller's membership from the database. The ID in the
    URL is never trusted on its own: non-members get 404, exactly as for a missing workspace."""
    return load_context(db, workspace_id, auth.user)


WorkspaceCtx = Annotated[WorkspaceContext, Depends(get_workspace_context)]


def get_ai(request: Request) -> AiService:
    ai: AiService = request.app.state.ai
    return ai


def get_storage(request: Request) -> Storage:
    storage: Storage = request.app.state.storage
    return storage


AiDep = Annotated[AiService, Depends(get_ai)]
StorageDep = Annotated[Storage, Depends(get_storage)]


def get_collection_service(ctx: WorkspaceCtx, db: DbSession, meta: Meta) -> CollectionService:
    return CollectionService(db, ctx, meta)


def get_document_service(
    ctx: WorkspaceCtx, db: DbSession, settings: SettingsDep, storage: StorageDep, meta: Meta
) -> DocumentService:
    return DocumentService(db, settings, storage, ctx, meta)


def get_chat_service(ctx: WorkspaceCtx, db: DbSession, settings: SettingsDep, ai: AiDep) -> ChatService:
    return ChatService(db, settings, ai, ctx)


CollectionServiceDep = Annotated[CollectionService, Depends(get_collection_service)]
DocumentServiceDep = Annotated[DocumentService, Depends(get_document_service)]
ChatServiceDep = Annotated[ChatService, Depends(get_chat_service)]
