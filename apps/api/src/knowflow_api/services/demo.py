"""The demo workspace: fictional sample documents, processed by the real pipeline."""

from __future__ import annotations

import logging

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from knowflow_api.core.config import Settings
from knowflow_api.core.errors import AppError
from knowflow_api.evaluation.dataset import DEMO_QUESTIONS, load_documents
from knowflow_api.models import User, Workspace, WorkspaceMembership, WorkspaceRole
from knowflow_api.security import rate_limit
from knowflow_api.services.audit import RequestMeta
from knowflow_api.services.collections import CollectionService
from knowflow_api.services.documents import DocumentService
from knowflow_api.services.workspaces import WorkspaceService, load_context
from knowflow_api.storage.base import Storage

logger = logging.getLogger("knowflow.demo")
DEMO_NAME = "Demo: Northwind Robotics"


def create_demo_workspace(
    db: Session, settings: Settings, storage: Storage, user: User, meta: RequestMeta
) -> Workspace:
    """One demo workspace per person: a second request returns the existing one."""
    rate_limit.hit(db, rate_limit.DEMO_PER_USER, str(user.id))
    db.commit()
    # Serialises two clicks by the same person until the workspace is committed.
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": f"demo:{user.id}"})
    existing = db.scalar(
        select(Workspace)
        .join(WorkspaceMembership, WorkspaceMembership.workspace_id == Workspace.id)
        .where(
            Workspace.is_demo.is_(True),
            Workspace.created_by_id == user.id,
            WorkspaceMembership.user_id == user.id,
            WorkspaceMembership.role == WorkspaceRole.OWNER,
        )
    )
    if existing is not None:
        db.rollback()
        return existing

    workspaces = WorkspaceService(db, settings)
    workspace = workspaces.create(user, DEMO_NAME, None, meta, is_demo=True)
    ctx = load_context(db, workspace.id, user)
    try:
        collections = CollectionService(db, ctx, meta)
        documents = DocumentService(db, settings, storage, ctx, meta)
        ids = {}
        for sample in load_documents():
            if sample.adversarial:
                continue
            if sample.collection not in ids:
                view = collections.create(sample.collection, "Fictional sample documents.")
                ids[sample.collection] = view.collection.id
            documents.upload(ids[sample.collection], sample.filename, sample.data, sample.title)
    except AppError:
        logger.error("Demo workspace could not be completed")
        db.rollback()
        workspaces.delete(ctx, meta)  # never leave a half-filled demo behind
        raise
    return workspace


def sample_questions(workspace: Workspace) -> list[str]:
    return list(DEMO_QUESTIONS) if workspace.is_demo else []
