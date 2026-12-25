from __future__ import annotations

from fastapi import APIRouter, Request, Response, status

from knowflow_api.core.config import APP_NAME, APP_VERSION
from knowflow_api.schemas.health import LivenessResponse, ReadinessResponse
from knowflow_api.services.health import HealthService

router = APIRouter(prefix="/health", tags=["health"])


@router.get("", response_model=LivenessResponse, summary="Liveness: the process is up")
def liveness() -> LivenessResponse:
    return LivenessResponse(status="ok", service=APP_NAME, version=APP_VERSION)


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    summary="Readiness: database, pgvector and migrations",
    responses={503: {"model": ReadinessResponse, "description": "A dependency is not ready"}},
)
def readiness(request: Request, response: Response) -> ReadinessResponse:
    result = HealthService(request.app.state.engine).readiness()
    if result.status != "ok":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return result
