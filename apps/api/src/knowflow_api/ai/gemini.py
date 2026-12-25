"""Google Gemini over its REST API (``generateContent`` and ``batchEmbedContents``).

* The key travels in the ``x-goog-api-key`` header, never in a URL.
* Every request has a timeout. Rate limits (429), server errors and network failures are retried
  with exponential back-off and jitter, honouring the provider's suggested delay when it is short.
* Error text from the provider is not copied into exceptions, because it can quote the prompt.
"""

from __future__ import annotations

import logging
import math
import random
import re
import time
from collections.abc import Callable, Sequence
from typing import Any

import httpx

from knowflow_api.ai.base import (
    EmbeddingText,
    GenerationRequest,
    GenerationResult,
    ProviderError,
    ProviderNotConfigured,
    ProviderRateLimited,
    ProviderRejected,
    ProviderTimeout,
    ProviderUnavailable,
)
from knowflow_api.core.config import Settings

logger = logging.getLogger("knowflow.ai")
MAX_RETRY_WAIT_SECONDS = 8.0


def _retry_delay_from_body(body: Any) -> float | None:
    """Gemini reports the wait as ``error.details[].retryDelay`` (for example ``"17s"``)."""
    try:
        for detail in body["error"]["details"]:
            match = re.fullmatch(r"(\d+(?:\.\d+)?)s", str(detail.get("retryDelay", "")))
            if match:
                return float(match.group(1))
    except (KeyError, TypeError, AttributeError):
        pass
    return None


class InvalidRequest(ProviderRejected):
    """HTTP 400: Gemini did not accept something in the request."""


class GeminiClient:
    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._key = settings.gemini_api_key
        self._max_retries = settings.ai_max_retries
        self._sleep = sleep
        self._http = httpx.Client(
            base_url=settings.gemini_base_url.rstrip("/") + "/",
            transport=transport,
        )

    def _once(self, path: str, payload: dict[str, Any], timeout: httpx.Timeout) -> dict[str, Any]:
        if self._key is None:
            raise ProviderNotConfigured("GEMINI_API_KEY is not set")
        try:
            response = self._http.post(
                path,
                json=payload,
                headers={"x-goog-api-key": self._key.get_secret_value()},
                timeout=timeout,
            )
        except httpx.TimeoutException:
            raise ProviderTimeout("Gemini did not answer in time") from None
        except httpx.HTTPError as exc:
            raise ProviderUnavailable(f"Gemini could not be reached ({type(exc).__name__})") from None
        try:
            body = response.json()
        except ValueError:
            body = None
        if response.status_code == 200 and isinstance(body, dict):
            return body
        if response.status_code == 429:
            raise ProviderRateLimited("Gemini rate limit reached", retry_after=_retry_delay_from_body(body))
        if response.status_code in (408, 504):
            raise ProviderTimeout(f"Gemini timed out (HTTP {response.status_code})")
        if response.status_code >= 500 or response.status_code == 200:
            raise ProviderUnavailable(f"Gemini server error (HTTP {response.status_code})")
        if response.status_code == 400:
            raise InvalidRequest("Gemini rejected the request (HTTP 400)")
        raise ProviderRejected(f"Gemini rejected the request (HTTP {response.status_code})")

    def call(self, path: str, payload: dict[str, Any], *, timeout_seconds: float) -> dict[str, Any]:
        timeout = httpx.Timeout(timeout_seconds, connect=min(10.0, timeout_seconds))
        attempt = 0
        while True:
            try:
                return self._once(path, payload, timeout)
            except ProviderError as exc:
                wait = exc.retry_after if exc.retry_after is not None else 0.5 * 2**attempt
                # A timeout already cost the full wait, so it is retried once at most.
                limit = min(self._max_retries, 1) if isinstance(exc, ProviderTimeout) else self._max_retries
                if not exc.retryable or attempt >= limit or wait > MAX_RETRY_WAIT_SECONDS:
                    raise
                attempt += 1
                logger.warning("AI provider call retried", extra={"error_code": exc.code, "attempt": attempt})
                self._sleep(wait + random.uniform(0, 0.25))  # noqa: S311 (jitter, not security)


class GeminiEmbeddings:
    name = "gemini"

    def __init__(self, client: GeminiClient, settings: Settings) -> None:
        self.client = client
        self.model = settings.gemini_embedding_model
        self.dimensions = settings.embedding_dimensions
        self._batch = settings.embedding_batch_size
        self._timeout = settings.ai_timeout_seconds
        # gemini-embedding-001 takes the task as a field; later models take it as a text prefix.
        self._uses_task_type = self.model == "gemini-embedding-001"

    def _request(self, text: str, title: str | None, *, query: bool) -> dict[str, Any]:
        request: dict[str, Any] = {
            "model": f"models/{self.model}",
            "outputDimensionality": self.dimensions,
        }
        if self._uses_task_type:
            request["taskType"] = "RETRIEVAL_QUERY" if query else "RETRIEVAL_DOCUMENT"
            if title and not query:
                request["title"] = title
        elif query:
            text = f"task: question answering | query: {text}"
        else:
            text = f"title: {title or 'none'} | text: {text}"
        request["content"] = {"parts": [{"text": text}]}
        return request

    def _embed(self, requests: list[dict[str, Any]]) -> list[list[float]]:
        body = self.client.call(
            f"models/{self.model}:batchEmbedContents", {"requests": requests}, timeout_seconds=self._timeout
        )
        try:
            vectors = [[float(x) for x in item["values"]] for item in body["embeddings"]]
        except (KeyError, TypeError, ValueError):
            raise ProviderUnavailable("Gemini returned an unreadable embedding response") from None
        if len(vectors) != len(requests):
            raise ProviderUnavailable("Gemini returned the wrong number of embeddings")
        normalised = []
        for vector in vectors:
            norm = math.sqrt(sum(v * v for v in vector))
            if len(vector) != self.dimensions or not math.isfinite(norm) or norm == 0:
                raise ProviderRejected("Gemini returned an embedding with an unexpected shape")
            normalised.append([v / norm for v in vector])  # shortened vectors may not be unit length
        return normalised

    def embed_documents(self, items: Sequence[EmbeddingText]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(items), self._batch):
            batch = items[start : start + self._batch]
            vectors += self._embed([self._request(i.text, i.title, query=False) for i in batch])
        return vectors

    def embed_query(self, text: str) -> list[float]:
        return self._embed([self._request(text, None, query=True)])[0]


class GeminiGeneration:
    name = "gemini"

    def __init__(self, client: GeminiClient, settings: Settings) -> None:
        self.client = client
        self.model = settings.gemini_generation_model
        self._timeout = settings.ai_generation_timeout_seconds
        self._thinking = settings.gemini_thinking_level

    def _call(self, payload: dict[str, Any]) -> dict[str, Any]:
        path = f"models/{self.model}:generateContent"
        if self._thinking != "default":
            config = {**payload["generationConfig"], "thinkingConfig": {"thinkingLevel": self._thinking}}
            try:
                return self.client.call(
                    path, {**payload, "generationConfig": config}, timeout_seconds=self._timeout
                )
            except InvalidRequest:
                # Not every model knows this option. Whether it was the reason shows below.
                body = self.client.call(path, payload, timeout_seconds=self._timeout)
                logger.warning("The model does not accept a thinking level", extra={"model": self.model})
                self._thinking = "default"
                return body
        return self.client.call(path, payload, timeout_seconds=self._timeout)

    def generate(self, request: GenerationRequest) -> GenerationResult:
        # No tools are declared, so the model can only return text: it cannot act on anything.
        body = self._call(
            {
                "systemInstruction": {"parts": [{"text": request.system}]},
                "contents": [
                    {"role": "model" if t.role == "assistant" else "user", "parts": [{"text": t.text}]}
                    for t in request.turns
                ],
                "generationConfig": {"maxOutputTokens": request.max_output_tokens},
            },
        )
        if not body.get("candidates"):
            raise ProviderRejected("Gemini returned no answer (the prompt was blocked)")
        candidate = body["candidates"][0]
        reason = candidate.get("finishReason")
        parts = (candidate.get("content") or {}).get("parts") or []
        text = "".join(str(p.get("text", "")) for p in parts if not p.get("thought")).strip()
        if not text:
            raise ProviderRejected(f"Gemini returned an empty answer (finish reason {reason})")
        usage = body.get("usageMetadata") or {}
        output = usage.get("candidatesTokenCount")
        thinking = usage.get("thoughtsTokenCount")
        return GenerationResult(
            text=text,
            model=str(body.get("modelVersion") or self.model)[:100],
            input_tokens=usage.get("promptTokenCount"),
            output_tokens=(output or 0) + (thinking or 0) if output is not None else None,
            truncated=reason == "MAX_TOKENS",
        )
