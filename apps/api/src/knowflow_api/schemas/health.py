from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

CheckStatus = Literal["ok", "error"]


class LivenessResponse(BaseModel):
    status: Literal["ok"]
    service: str
    version: str


class CheckResult(BaseModel):
    status: CheckStatus
    detail: str | None = None


class ReadinessChecks(BaseModel):
    database: CheckResult
    pgvector: CheckResult
    migrations: CheckResult


class ReadinessResponse(BaseModel):
    status: Literal["ok", "degraded"]
    checks: ReadinessChecks
