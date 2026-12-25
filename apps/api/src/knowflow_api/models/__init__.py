"""All ORM models. Importing this package registers every table on ``Base.metadata``."""

from knowflow_api.db.base import SUPPORTED_EMBEDDING_DIMENSIONS, Base
from knowflow_api.models.chat import Conversation, Feedback, Message
from knowflow_api.models.documents import (
    CollectionMembership,
    Document,
    DocumentChunk,
    DocumentCollection,
    StoredFile,
)
from knowflow_api.models.enums import (
    AnswerOutcome,
    AuthTokenPurpose,
    CollectionRole,
    DocumentStatus,
    FeedbackRating,
    InvitationStatus,
    JobStatus,
    MessageRole,
    WorkspaceRole,
)
from knowflow_api.models.identity import AuthToken, RateLimitBucket, User, UserSession
from knowflow_api.models.operations import AiCall, AuditEvent, EvaluationRun, Job
from knowflow_api.models.workspace import Workspace, WorkspaceInvitation, WorkspaceMembership

__all__ = [
    "SUPPORTED_EMBEDDING_DIMENSIONS",
    "AiCall",
    "AnswerOutcome",
    "AuditEvent",
    "AuthToken",
    "AuthTokenPurpose",
    "Base",
    "CollectionMembership",
    "CollectionRole",
    "Conversation",
    "Document",
    "DocumentChunk",
    "DocumentCollection",
    "DocumentStatus",
    "EvaluationRun",
    "Feedback",
    "FeedbackRating",
    "InvitationStatus",
    "Job",
    "JobStatus",
    "Message",
    "MessageRole",
    "RateLimitBucket",
    "StoredFile",
    "User",
    "UserSession",
    "Workspace",
    "WorkspaceInvitation",
    "WorkspaceMembership",
    "WorkspaceRole",
]
