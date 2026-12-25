"""The AI provider interface. Application code depends on this module only, never on a vendor."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from knowflow_api.core.errors import AppError


class ProviderError(Exception):
    """A failed provider call. Messages are written here and never include provider responses,
    prompts or keys, so they are safe to log."""

    code = "AI_PROVIDER_ERROR"
    retryable = True

    def __init__(self, message: str, *, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class ProviderRateLimited(ProviderError):
    code = "AI_RATE_LIMITED"


class ProviderTimeout(ProviderError):
    code = "AI_TIMEOUT"


class ProviderUnavailable(ProviderError):
    code = "AI_UNAVAILABLE"


class ProviderRejected(ProviderError):
    """The provider refused the request (bad key, unknown model, blocked content)."""

    code = "AI_REJECTED"
    retryable = False


class ProviderNotConfigured(ProviderError):
    code = "AI_NOT_CONFIGURED"
    retryable = False


@dataclass(frozen=True)
class EmbeddingText:
    text: str
    title: str | None = None


@dataclass(frozen=True)
class ChatTurn:
    role: Literal["user", "assistant"]
    text: str


@dataclass(frozen=True)
class GenerationRequest:
    """``system`` holds trusted instructions only. Document text and user text go in ``turns``."""

    system: str
    turns: Sequence[ChatTurn]
    max_output_tokens: int


@dataclass(frozen=True)
class GenerationResult:
    text: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    truncated: bool = False


class EmbeddingProvider(Protocol):
    name: str
    model: str
    dimensions: int

    def embed_documents(self, items: Sequence[EmbeddingText]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class GenerationProvider(Protocol):
    name: str
    model: str

    def generate(self, request: GenerationRequest) -> GenerationResult: ...


_USER_MESSAGES = {
    "AI_RATE_LIMITED": (503, "The AI service is busy right now. Please try again in a minute."),
    "AI_TIMEOUT": (504, "The AI service took too long to answer. Please try again."),
    "AI_UNAVAILABLE": (503, "The AI service is temporarily unavailable. Please try again."),
    "AI_NOT_CONFIGURED": (503, "The AI service is not configured on this server."),
    "AI_REJECTED": (502, "The AI service could not process this request."),
}


def to_app_error(error: ProviderError) -> AppError:
    """What an API client sees: a stable code and a plain message, no provider details."""
    status, message = _USER_MESSAGES.get(error.code, (502, "The AI service failed. Please try again."))
    headers = {"Retry-After": str(max(1, round(error.retry_after)))} if error.retry_after else None
    return AppError(status, error.code, message, headers=headers)
