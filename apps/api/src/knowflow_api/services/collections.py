"""Collections and who may use them.

Access rules (always evaluated in SQL against current memberships):

* Workspace owners and admins manage every collection.
* Other members only see collections they were added to: ``viewer`` reads and searches,
  ``editor`` also uploads, renames, moves, reprocesses and deletes documents.
* Anything outside a caller's access answers 404, exactly like something that does not exist.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import Select, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from knowflow_api.core.errors import AppError
from knowflow_api.jobs.documents import enqueue_file_deletion
from knowflow_api.models import (
    CollectionMembership,
    CollectionRole,
    Document,
    DocumentCollection,
    User,
    WorkspaceMembership,
    WorkspaceRole,
)
from knowflow_api.services.audit import RequestMeta, record
from knowflow_api.services.workspaces import WorkspaceContext, forbidden

Access = Literal["manager", "editor", "viewer"]


def collection_not_found() -> AppError:
    return AppError(404, "COLLECTION_NOT_FOUND", "Collection not found.")


def is_manager(ctx: WorkspaceContext) -> bool:
    return ctx.role in (WorkspaceRole.OWNER, WorkspaceRole.ADMIN)


def accessible_collection_ids(ctx: WorkspaceContext) -> Select[uuid.UUID]:
    """The one definition of "documents this person may read", used by every query that returns
    document data, including retrieval for the assistant. The workspace role is read again inside
    the query, so access removed a moment ago is already gone."""
    membership = select(WorkspaceMembership.id).where(
        WorkspaceMembership.workspace_id == ctx.workspace.id, WorkspaceMembership.user_id == ctx.user.id
    )
    managed = membership.where(WorkspaceMembership.role.in_((WorkspaceRole.OWNER, WorkspaceRole.ADMIN)))
    granted = select(CollectionMembership.collection_id).where(
        CollectionMembership.workspace_id == ctx.workspace.id, CollectionMembership.user_id == ctx.user.id
    )
    return select(DocumentCollection.id).where(
        DocumentCollection.workspace_id == ctx.workspace.id,
        managed.exists() | DocumentCollection.id.in_(granted),
    )


@dataclass(frozen=True)
class CollectionView:
    collection: DocumentCollection
    access: Access
    document_count: int


class CollectionService:
    def __init__(self, db: Session, ctx: WorkspaceContext, meta: RequestMeta) -> None:
        self.db = db
        self.ctx = ctx
        self.meta = meta

    def _record(self, action: str, collection_id: uuid.UUID, details: dict[str, object]) -> None:
        record(
            self.db,
            self.meta,
            action,
            actor_id=self.ctx.user.id,
            workspace_id=self.ctx.workspace.id,
            target_type="collection",
            target_id=collection_id,
            details=details,
        )

    # ---------------------------------------------------------------- access
    def _access(self, collection_id: uuid.UUID) -> Access:
        if is_manager(self.ctx):
            return "manager"
        role = self.db.scalar(
            select(CollectionMembership.role).where(
                CollectionMembership.collection_id == collection_id,
                CollectionMembership.user_id == self.ctx.user.id,
            )
        )
        return "editor" if role is CollectionRole.EDITOR else "viewer"

    def get(self, collection_id: uuid.UUID) -> tuple[DocumentCollection, Access]:
        collection = self.db.scalar(
            select(DocumentCollection).where(
                DocumentCollection.id == collection_id,
                DocumentCollection.id.in_(accessible_collection_ids(self.ctx)),
            )
        )
        if collection is None:
            raise collection_not_found()
        return collection, self._access(collection_id)

    def require_editor(self, collection_id: uuid.UUID) -> DocumentCollection:
        collection, access = self.get(collection_id)
        if access == "viewer":
            raise forbidden("You can view this collection but not change it.")
        return collection

    def _require_manager(self) -> None:
        self.ctx.require(WorkspaceRole.ADMIN)

    # ---------------------------------------------------------------- collections
    def view(self, collection: DocumentCollection, access: Access) -> CollectionView:
        count = self.db.scalar(select(func.count()).where(Document.collection_id == collection.id)) or 0
        return CollectionView(collection, access, int(count))

    def list_all(self) -> list[CollectionView]:
        counts = (
            select(Document.collection_id, func.count().label("n"))
            .where(Document.workspace_id == self.ctx.workspace.id)
            .group_by(Document.collection_id)
            .subquery()
        )
        rows = self.db.execute(
            select(DocumentCollection, func.coalesce(counts.c.n, 0))
            .outerjoin(counts, counts.c.collection_id == DocumentCollection.id)
            .where(DocumentCollection.id.in_(accessible_collection_ids(self.ctx)))
            .order_by(func.lower(DocumentCollection.name))
        ).all()
        roles = {
            row.collection_id: row.role
            for row in self.db.scalars(
                select(CollectionMembership).where(
                    CollectionMembership.workspace_id == self.ctx.workspace.id,
                    CollectionMembership.user_id == self.ctx.user.id,
                )
            )
        }
        manager = is_manager(self.ctx)

        def access(collection_id: uuid.UUID) -> Access:
            if manager:
                return "manager"
            return "editor" if roles.get(collection_id) is CollectionRole.EDITOR else "viewer"

        return [CollectionView(c, access(c.id), int(n)) for c, n in rows]

    def create(self, name: str, description: str | None) -> CollectionView:
        self._require_manager()
        collection = DocumentCollection(
            workspace_id=self.ctx.workspace.id,
            name=name,
            description=description,
            created_by_id=self.ctx.user.id,
        )
        self.db.add(collection)
        self._flush_name()
        self._record("collection.created", collection.id, {"name": name})
        self.db.commit()
        return CollectionView(collection, "manager", 0)

    def update(self, collection_id: uuid.UUID, changes: dict[str, str | None]) -> CollectionView:
        collection, access = self.get(collection_id)
        self._require_manager()
        for field, value in changes.items():
            setattr(collection, field, value)
        self._flush_name()
        self._record("collection.updated", collection.id, {"fields": sorted(changes)})
        self.db.commit()
        return self.view(collection, access)

    def _flush_name(self) -> None:
        try:
            self.db.flush()
        except IntegrityError:
            self.db.rollback()
            raise AppError(
                409, "COLLECTION_NAME_TAKEN", "A collection with this name already exists."
            ) from None

    def delete(self, collection_id: uuid.UUID) -> None:
        collection, _ = self.get(collection_id)
        self._require_manager()
        # Lock the collection so no upload can add a document between listing and deleting.
        self.db.execute(
            select(DocumentCollection.id).where(DocumentCollection.id == collection.id).with_for_update()
        )
        ids = self.db.scalars(select(Document.id).where(Document.collection_id == collection.id)).all()
        enqueue_file_deletion(self.db, [f"{self.ctx.workspace.id}/{i}" for i in ids])
        self._record("collection.deleted", collection.id, {"name": collection.name, "documents": len(ids)})
        self.db.delete(collection)
        self.db.commit()

    # ---------------------------------------------------------------- members
    def members(self, collection_id: uuid.UUID) -> list[tuple[User, CollectionRole]]:
        self.get(collection_id)
        self._require_manager()
        rows = self.db.execute(
            select(User, CollectionMembership.role)
            .join(CollectionMembership, CollectionMembership.user_id == User.id)
            .where(CollectionMembership.collection_id == collection_id)
            .order_by(func.lower(User.display_name))
        ).all()
        return [(user, role) for user, role in rows]

    def set_member(self, collection_id: uuid.UUID, user_id: uuid.UUID, role: CollectionRole) -> None:
        collection, _ = self.get(collection_id)
        self._require_manager()
        is_member = self.db.scalar(
            select(WorkspaceMembership.id).where(
                WorkspaceMembership.workspace_id == self.ctx.workspace.id,
                WorkspaceMembership.user_id == user_id,
            )
        )
        if is_member is None:
            raise AppError(404, "MEMBER_NOT_FOUND", "That person is not a member of this workspace.")
        membership = self.db.scalar(
            select(CollectionMembership)
            .where(
                CollectionMembership.collection_id == collection.id, CollectionMembership.user_id == user_id
            )
            .with_for_update()
        )
        if membership is None:
            self.db.add(
                CollectionMembership(
                    workspace_id=self.ctx.workspace.id,
                    collection_id=collection.id,
                    user_id=user_id,
                    role=role,
                )
            )
        else:
            membership.role = role
        self._record(
            "collection.access_granted", collection.id, {"user_id": str(user_id), "role": role.value}
        )
        try:
            self.db.commit()
        except IntegrityError:  # added or removed at the same moment by someone else
            self.db.rollback()
            raise AppError(409, "CONFLICT", "Access changed at the same time. Please try again.") from None

    def remove_member(self, collection_id: uuid.UUID, user_id: uuid.UUID) -> None:
        collection, _ = self.get(collection_id)
        self._require_manager()
        membership = self.db.scalar(
            select(CollectionMembership).where(
                CollectionMembership.collection_id == collection.id, CollectionMembership.user_id == user_id
            )
        )
        if membership is None:
            raise AppError(404, "MEMBER_NOT_FOUND", "That person has no access to this collection.")
        self.db.delete(membership)
        self._record("collection.access_removed", collection.id, {"user_id": str(user_id)})
        self.db.commit()
