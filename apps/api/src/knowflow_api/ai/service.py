"""The providers the application uses, wrapped so every call is measured.

``AiService`` records latency, outcome and token counts in ``ai_calls`` in its own transaction:
a failed call is recorded even though the surrounding request is rolled back. It stores no
prompts, answers or document text.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable, Sequence

from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from knowflow_api.ai.base import (
    EmbeddingProvider,
    EmbeddingText,
    GenerationProvider,
    GenerationRequest,
    GenerationResult,
    ProviderError,
)
from knowflow_api.ai.gemini import GeminiClient, GeminiEmbeddings, GeminiGeneration
from knowflow_api.ai.mock import MockEmbeddings, MockGeneration
from knowflow_api.core.config import Settings
from knowflow_api.core.request_context import get_request_id
from knowflow_api.models import AiCall

logger = logging.getLogger("knowflow.ai")

# Starting points, not measured truths: the mock's hashed vectors score unrelated text near 0, while
# Gemini scores it well above 0. Tune RETRIEVAL_MIN_SIMILARITY with the evaluation command.
DEFAULT_MIN_SIMILARITY = {"mock": 0.15, "gemini": 0.55}


class AiService:
    def __init__(self, engine: Engine, embeddings: EmbeddingProvider, generation: GenerationProvider) -> None:
        self.engine = engine
        self.embeddings = embeddings
        self.generation = generation

    def embed_documents(
        self, items: Sequence[EmbeddingText], workspace_id: uuid.UUID | None
    ) -> list[list[float]]:
        return self._measure(
            "embed_documents", self.embeddings, workspace_id, lambda: self.embeddings.embed_documents(items)
        )

    def embed_query(self, text: str, workspace_id: uuid.UUID | None) -> list[float]:
        return self._measure(
            "embed_query", self.embeddings, workspace_id, lambda: self.embeddings.embed_query(text)
        )

    def generate(self, request: GenerationRequest, workspace_id: uuid.UUID | None) -> GenerationResult:
        return self._measure(
            "generate", self.generation, workspace_id, lambda: self.generation.generate(request)
        )

    def _measure[T](
        self,
        operation: str,
        provider: EmbeddingProvider | GenerationProvider,
        workspace_id: uuid.UUID | None,
        call: Callable[[], T],
    ) -> T:
        started = time.perf_counter()
        error: ProviderError | None = None
        result: T | None = None
        try:
            result = call()
            return result
        except ProviderError as exc:
            error = exc
            raise
        finally:
            usage = result if isinstance(result, GenerationResult) else None
            self._record(
                AiCall(
                    workspace_id=workspace_id,
                    operation=operation,
                    provider=provider.name,
                    model=provider.model,
                    ok=result is not None,
                    error_code=error.code if error else (None if result is not None else "INTERNAL"),
                    latency_ms=round((time.perf_counter() - started) * 1000),
                    input_tokens=usage.input_tokens if usage else None,
                    output_tokens=usage.output_tokens if usage else None,
                    request_id=get_request_id(),
                )
            )

    def _record(self, call: AiCall) -> None:
        logger.info(
            "AI call",
            extra={
                "operation": call.operation,
                "provider": call.provider,
                "model": call.model,
                "ok": call.ok,
                "error_code": call.error_code,
                "duration_ms": call.latency_ms,
            },
        )
        try:
            with Session(self.engine) as db:
                db.add(call)
                db.commit()
        except SQLAlchemyError:  # metrics must never break the feature
            logger.warning("AI call metrics could not be stored")


def build_ai_service(settings: Settings, engine: Engine) -> AiService:
    if settings.ai_provider == "mock":
        return AiService(engine, MockEmbeddings(settings.embedding_dimensions), MockGeneration())
    client = GeminiClient(settings)
    return AiService(engine, GeminiEmbeddings(client, settings), GeminiGeneration(client, settings))


def min_similarity(settings: Settings) -> float:
    if settings.retrieval_min_similarity is not None:
        return settings.retrieval_min_similarity
    return DEFAULT_MIN_SIMILARITY[settings.ai_provider]
