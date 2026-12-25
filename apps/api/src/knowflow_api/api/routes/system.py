"""AI status, demo workspace, admin dashboard and the Prometheus endpoint."""

from __future__ import annotations

import hmac
from typing import Annotated, Literal

from fastapi import APIRouter, Header, Query, Response, status
from fastapi.responses import PlainTextResponse

from knowflow_api.api.deps import AiDep, CurrentAuth, DbSession, Meta, SettingsDep, StorageDep, WorkspaceCtx
from knowflow_api.core.errors import AppError
from knowflow_api.schemas.admin import AdminOverviewOut
from knowflow_api.schemas.chat import AiStatusOut, EvaluationOut, SampleQuestionsOut
from knowflow_api.schemas.workspaces import WorkspaceOut
from knowflow_api.services.admin import AdminService, prometheus_text
from knowflow_api.services.demo import create_demo_workspace, sample_questions

router = APIRouter()


@router.get("/ai/status", response_model=AiStatusOut, tags=["system"])
def ai_status(_: CurrentAuth, settings: SettingsDep, ai: AiDep) -> AiStatusOut:
    """Tells the UI whether answers come from the real provider. Never includes the key."""
    mode: Literal["live", "demo", "unavailable"] = "live" if settings.ai_configured else "unavailable"
    if settings.ai_provider == "mock":
        mode = "demo"
    return AiStatusOut(
        mode=mode,
        provider=ai.generation.name,
        generation_model=ai.generation.model,
        embedding_model=ai.embeddings.model,
    )


@router.post(
    "/demo/workspace", response_model=WorkspaceOut, status_code=status.HTTP_201_CREATED, tags=["demo"]
)
def create_demo(
    auth: CurrentAuth, db: DbSession, settings: SettingsDep, storage: StorageDep, meta: Meta
) -> WorkspaceOut:
    w = create_demo_workspace(db, settings, storage, auth.user, meta)
    return WorkspaceOut(
        id=w.id,
        name=w.name,
        slug=w.slug,
        role="owner",
        member_count=1,
        is_demo=True,
        created_at=w.created_at,
    )


@router.get("/workspaces/{workspace_id}/sample-questions", response_model=SampleQuestionsOut, tags=["demo"])
def list_sample_questions(ctx: WorkspaceCtx) -> SampleQuestionsOut:
    return SampleQuestionsOut(questions=sample_questions(ctx.workspace))


@router.get("/workspaces/{workspace_id}/admin/overview", response_model=AdminOverviewOut, tags=["admin"])
def admin_overview(ctx: WorkspaceCtx, db: DbSession) -> AdminOverviewOut:
    return AdminService(db, ctx).overview()


@router.get(
    "/workspaces/{workspace_id}/admin/evaluations", response_model=list[EvaluationOut], tags=["admin"]
)
def admin_evaluations(
    ctx: WorkspaceCtx, db: DbSession, limit: Annotated[int, Query(ge=1, le=50)] = 10
) -> list[EvaluationOut]:
    return [
        EvaluationOut.model_validate(run, from_attributes=True)
        for run in AdminService(db, ctx).evaluations(limit)
    ]


@router.get("/metrics", tags=["system"], summary="Prometheus metrics (requires METRICS_TOKEN)")
def metrics(
    db: DbSession, settings: SettingsDep, authorization: Annotated[str | None, Header()] = None
) -> Response:
    if settings.metrics_token is None:
        raise AppError(404, "NOT_FOUND", "The requested resource was not found.")
    expected = f"Bearer {settings.metrics_token.get_secret_value()}"
    if not hmac.compare_digest((authorization or "").encode(), expected.encode()):
        raise AppError(401, "UNAUTHENTICATED", "A valid metrics token is required.")
    return PlainTextResponse(prometheus_text(db), media_type="text/plain; version=0.0.4")
