"""Top-level API router. Each feature module contributes its own router here."""

from __future__ import annotations

from fastapi import APIRouter

from knowflow_api.api.routes import auth, chat, documents, health, invitations, system, workspaces

api_router = APIRouter(prefix="/api")
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(workspaces.router)
api_router.include_router(invitations.router)
api_router.include_router(documents.router)
api_router.include_router(chat.router)
api_router.include_router(system.router)
