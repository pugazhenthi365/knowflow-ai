"""The Gemini client against a scripted transport, and call metrics. No network is used."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable

import httpx
import pytest
from knowflow_api.ai.base import (
    ChatTurn,
    EmbeddingText,
    GenerationRequest,
    ProviderError,
    ProviderNotConfigured,
    ProviderRateLimited,
    ProviderRejected,
    ProviderTimeout,
    ProviderUnavailable,
)
from knowflow_api.ai.gemini import GeminiClient, GeminiEmbeddings, GeminiGeneration
from knowflow_api.ai.mock import MockEmbeddings, MockGeneration
from knowflow_api.ai.service import AiService, build_ai_service
from knowflow_api.ai.text import is_small_talk, overview_subject, stem
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from tests.conftest import make_settings

KEY = "AIza-very-secret-test-key"
Handler = Callable[[httpx.Request], httpx.Response]


class Script:
    """Answers requests from a list and records what was sent."""

    def __init__(self, *steps: httpx.Response | Exception) -> None:
        self.steps = list(steps)
        self.requests: list[httpx.Request] = []
        self.waits: list[float] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        return step

    def body(self, index: int = -1) -> dict[str, object]:
        return dict(json.loads(self.requests[index].content))


def _client(script: Script, **overrides: object) -> tuple[GeminiClient, object]:
    settings = make_settings(**{"ai_provider": "gemini", "gemini_api_key": KEY, **overrides})
    return GeminiClient(settings, transport=httpx.MockTransport(script), sleep=script.waits.append), settings


def _generation(script: Script, **overrides: object) -> GeminiGeneration:
    client, settings = _client(script, **overrides)
    return GeminiGeneration(client, settings)  # type: ignore[arg-type]


def _embeddings(script: Script, **overrides: object) -> GeminiEmbeddings:
    client, settings = _client(script, **overrides)
    return GeminiEmbeddings(client, settings)  # type: ignore[arg-type]


def _answer(text_: str = "Hello [1]", **extra: object) -> httpx.Response:
    candidate = {"content": {"parts": [{"text": text_}]}, "finishReason": "STOP", **extra}
    return httpx.Response(
        200,
        json={
            "candidates": [candidate],
            "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 4, "thoughtsTokenCount": 3},
            "modelVersion": "gemini-helium-001",
        },
    )


REQUEST = GenerationRequest(
    "RULES", [ChatTurn("user", "a"), ChatTurn("assistant", "b"), ChatTurn("user", "c")], 99
)


def test_generation_request_and_response() -> None:
    script = Script(_answer())
    result = _generation(script).generate(REQUEST)
    assert (result.text, result.model, result.input_tokens, result.output_tokens) == (
        "Hello [1]",
        "gemini-helium-001",
        10,
        7,
    )
    sent = script.requests[0]
    assert sent.url.path.endswith(":generateContent") and sent.url.scheme == "https"
    assert sent.headers["x-goog-api-key"] == KEY and KEY not in str(sent.url)
    body = script.body()
    assert body["systemInstruction"] == {"parts": [{"text": "RULES"}]}
    assert [c["role"] for c in body["contents"]] == ["user", "model", "user"]  # type: ignore[index,attr-defined]
    assert body["generationConfig"]["maxOutputTokens"] == 99  # type: ignore[index]
    assert "tools" not in body


def test_hidden_reasoning_is_left_out_and_cut_answers_are_marked() -> None:
    response = _answer(
        content={"parts": [{"text": "thinking", "thought": True}, {"text": "Hi"}]}, finishReason="MAX_TOKENS"
    )
    result = _generation(Script(response)).generate(REQUEST)
    assert result.text == "Hi" and result.truncated


@pytest.mark.parametrize("body", [{}, {"candidates": []}, {"candidates": [{"finishReason": "SAFETY"}]}])
def test_blocked_or_empty_answers_are_errors(body: dict[str, object]) -> None:
    with pytest.raises(ProviderRejected):
        _generation(Script(httpx.Response(200, json=body))).generate(REQUEST)


def test_rate_limits_and_server_errors_are_retried_with_the_suggested_wait() -> None:
    limited = httpx.Response(429, json={"error": {"details": [{"retryDelay": "3s"}]}})
    script = Script(limited, httpx.Response(503), _answer())
    assert _generation(script).generate(REQUEST).text == "Hello [1]"
    assert 3 <= script.waits[0] < 3.3 and 1 <= script.waits[1] < 1.3


def test_a_long_suggested_wait_is_passed_on_instead_of_blocking_the_request() -> None:
    script = Script(httpx.Response(429, json={"error": {"details": [{"retryDelay": "40s"}]}}))
    with pytest.raises(ProviderRateLimited) as error:
        _generation(script).generate(REQUEST)
    assert error.value.retry_after == 40 and script.waits == []


@pytest.mark.parametrize(
    ("step", "error", "calls"),
    [
        (httpx.ReadTimeout("t"), ProviderTimeout, 2),
        (httpx.ConnectError("c"), ProviderUnavailable, 3),
        (httpx.Response(500), ProviderUnavailable, 3),
        (httpx.Response(200, text="<html>"), ProviderUnavailable, 3),
        (httpx.Response(400, json={"error": {"message": "secret prompt text"}}), ProviderRejected, 2),
        (httpx.Response(403), ProviderRejected, 1),
    ],
)
def test_failures_give_up_after_a_limited_number_of_calls(
    step: httpx.Response | Exception, error: type[ProviderError], calls: int
) -> None:
    script = Script(*[step] * 5)
    with pytest.raises(error) as raised:
        _generation(script, ai_max_retries=2).generate(REQUEST)
    assert len(script.requests) == calls
    assert "secret prompt text" not in str(raised.value) and KEY not in str(raised.value)


def test_a_missing_key_never_sends_a_request() -> None:
    script = Script()
    with pytest.raises(ProviderNotConfigured):
        _generation(script, gemini_api_key="").generate(REQUEST)
    assert script.requests == []


def _vectors(n: int, dims: int = 768) -> httpx.Response:
    return httpx.Response(200, json={"embeddings": [{"values": [3.0, 4.0] + [0.0] * (dims - 2)}] * n})


def test_embeddings_are_batched_prefixed_and_normalised() -> None:
    script = Script(_vectors(2), _vectors(1), _vectors(1))
    provider = _embeddings(script, embedding_batch_size=2)
    vectors = provider.embed_documents(
        [EmbeddingText("t1", "Guide"), EmbeddingText("t2"), EmbeddingText("t3")]
    )
    assert len(vectors) == 3 and vectors[0][:2] == [0.6, 0.8]
    first = script.body(0)["requests"][0]  # type: ignore[index]
    assert first["content"]["parts"][0]["text"] == "title: Guide | text: t1"
    assert first["outputDimensionality"] == 768 and "taskType" not in first
    provider.embed_query("why?")
    query = script.body()["requests"][0]  # type: ignore[index]
    assert query["content"]["parts"][0]["text"] == "task: question answering | query: why?"


def test_the_older_embedding_model_gets_a_task_type() -> None:
    script = Script(_vectors(1), _vectors(1))
    provider = _embeddings(script, gemini_embedding_model="gemini-embedding-001")
    provider.embed_documents([EmbeddingText("t", "Guide")])
    request = script.body()["requests"][0]  # type: ignore[index]
    assert (request["taskType"], request["title"]) == ("RETRIEVAL_DOCUMENT", "Guide")
    provider.embed_query("q")
    assert script.body()["requests"][0]["taskType"] == "RETRIEVAL_QUERY"  # type: ignore[index]


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (_vectors(1, dims=1536), ProviderRejected),
        (_vectors(2), ProviderUnavailable),
        (httpx.Response(200, json={"embeddings": [{}]}), ProviderUnavailable),
    ],
)
def test_unusable_embeddings_are_never_stored(response: httpx.Response, error: type[ProviderError]) -> None:
    with pytest.raises(error):
        _embeddings(Script(response), ai_max_retries=0).embed_query("q")


# ------------------------------------------------------------------ mock and metrics
def test_the_mock_is_deterministic_and_ranks_shared_words() -> None:
    mock = MockEmbeddings(768)
    query = mock.embed_query("annual leave days")
    near, far = mock.embed_documents(
        [EmbeddingText("27 days of annual leave"), EmbeddingText("battery charger")]
    )
    assert mock.embed_query("annual leave days") == query

    def cosine(v: list[float]) -> float:
        return sum(a * b for a, b in zip(query, v, strict=True))

    assert cosine(near) > 0.5 > abs(cosine(far))


def test_every_call_is_recorded_without_content(
    engine: Engine, db: Session, caplog: pytest.LogCaptureFixture
) -> None:
    class Failing(MockGeneration):
        def generate(self, request: GenerationRequest) -> object:  # type: ignore[override]
            raise ProviderTimeout("slow")

    caplog.set_level(logging.INFO)
    ai = AiService(engine, MockEmbeddings(768), Failing())
    ai.embed_query("private question", None)
    with pytest.raises(ProviderTimeout):
        ai.generate(REQUEST, None)
    rows = db.execute(text("SELECT operation, ok, error_code FROM ai_calls ORDER BY created_at")).all()
    assert [tuple(r) for r in rows] == [("embed_query", True, None), ("generate", False, "AI_TIMEOUT")]
    dump = str(db.execute(text("SELECT * FROM ai_calls")).all()) + caplog.text
    assert "private question" not in dump and "RULES" not in dump


def test_the_provider_follows_the_configuration(engine: Engine) -> None:
    assert build_ai_service(make_settings(), engine).generation.name == "mock"
    gemini = build_ai_service(make_settings(ai_provider="gemini", gemini_api_key=KEY), engine)
    assert gemini.generation.name == gemini.embeddings.name == "gemini"


def test_answers_get_more_time_than_embeddings_and_little_thinking() -> None:
    script = Script(_answer(), _vectors(1))
    _generation(script).generate(REQUEST)
    _embeddings(script).embed_query("q")
    assert [r.extensions["timeout"]["read"] for r in script.requests] == [55, 30]
    assert script.body(0)["generationConfig"] == {
        "maxOutputTokens": 99,
        "thinkingConfig": {"thinkingLevel": "low"},
    }


def test_a_model_without_a_thinking_level_still_answers() -> None:
    script = Script(httpx.Response(400, json={}), _answer(), _answer())
    generation = _generation(script)
    assert generation.generate(REQUEST).text == "Hello [1]"
    assert generation.generate(REQUEST).text == "Hello [1]"  # remembered, so no third refusal
    assert [("thinkingConfig" in str(script.body(i))) for i in range(3)] == [True, False, False]


def test_a_wrong_key_is_still_reported() -> None:
    script = Script(httpx.Response(400, json={}), httpx.Response(400, json={}))
    with pytest.raises(ProviderRejected):
        _generation(script).generate(REQUEST)


@pytest.mark.parametrize(
    "text_",
    [
        "hi",
        "Hello!",
        "hey there",
        "Good morning",
        "thanks a lot",
        "What can you do?",
        "help me",
        "OK, thanks!",
    ],
)
def test_small_talk_is_recognised(text_: str) -> None:
    assert is_small_talk(text_)


@pytest.mark.parametrize(
    "text_",
    ["history", "hi, how many leave days do I get?", "help desk phone number", "Who are you customers?", "?"],
)
def test_questions_are_not_small_talk(text_: str) -> None:
    assert not is_small_talk(text_)


@pytest.mark.parametrize(
    ("question", "subject"),
    [
        ("what is that document about", []),
        ("What is it about?", []),
        ("Summarize this file", []),
        ("What is the employee handbook about?", ["employee", "handbook"]),
        ("Give me a summary of the travel policy", ["travel", "policy"]),
        ("What does the document say about parental leave?", ["parental", "leave"]),
        ("Tell me about vacation", None),
        ("How long is the battery warranty?", None),
    ],
)
def test_questions_about_whole_documents_are_recognised(question: str, subject: list[str] | None) -> None:
    assert overview_subject(question) == (None if subject is None else [stem(w) for w in subject])
