"""Admin dashboard, metrics, demo workspace, AI status, evaluation and account settings."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from knowflow_api.ai.service import build_ai_service
from knowflow_api.core.config import Settings
from knowflow_api.evaluation import metrics
from knowflow_api.evaluation.__main__ import main as evaluate
from knowflow_api.evaluation.report import to_markdown
from knowflow_api.evaluation.runner import Evaluator
from knowflow_api.main import create_app
from sqlalchemy import Engine, text

from tests.conftest import make_settings
from tests.support import (
    PASSWORD,
    Api,
    User,
    add_document,
    add_member,
    ask,
    create_collection,
    create_workspace,
    run_jobs,
    signup,
)


@pytest.fixture(autouse=True)
def _clean(client: TestClient) -> Iterator[None]:
    yield


@pytest.fixture
def owner(app: FastAPI, engine: Engine) -> User:
    return signup(app, engine, "owner@example.com")


# ------------------------------------------------------------------ admin dashboard
def test_overview_counts_only_this_workspace(app: FastAPI, engine: Engine, owner: User) -> None:
    ws, other = create_workspace(owner), create_workspace(owner, "Other")
    col = create_collection(owner, ws)
    add_document(app, owner, ws, col, "a.md", "# Leave\n\nThe annual leave allowance is 27 days.")
    add_document(app, owner, ws, col, "bad.pdf", b"%PDF-1.7 broken")
    assert ask(owner, ws, "What is the annual leave allowance?").status_code == 201
    assert ask(owner, ws, "What is the capital of France?").status_code == 201
    body = owner.api.get(f"/api/workspaces/{ws}/admin/overview").json()
    assert body["documents"]["by_status"] == {
        "uploaded": 0, "queued": 0, "processing": 0, "indexed": 1, "failed": 1,
    }  # fmt: skip
    assert body["processing"]["jobs_by_status"] == {"succeeded": 1, "dead": 1}
    assert "damaged" in body["processing"]["recent_failures"][0]["error_message"]
    usage = body["usage"]
    assert (usage["questions"], usage["answered"], usage["insufficient"], usage["active_people"]) == (
        2,
        1,
        1,
        1,
    )
    assert len(usage["by_day"]) == 14 and usage["by_day"][-1]["questions"] == 2
    assert usage["input_tokens"] > 0
    assert {a["operation"]: a["calls"] for a in body["ai"]} == {
        "embed_documents": 1,
        "embed_query": 2,
        "generate": 1,
    }
    empty = owner.api.get(f"/api/workspaces/{other}/admin/overview").json()
    assert empty["documents"]["total"] == empty["usage"]["questions"] == 0 and empty["ai"] == []


def test_the_dashboard_is_for_admins(app: FastAPI, engine: Engine, owner: User) -> None:
    ws = create_workspace(owner)
    member, outsider = signup(app, engine, "m@example.com"), signup(app, engine, "o@example.com")
    add_member(owner, ws, member)
    for path in ("admin/overview", "admin/evaluations", "feedback"):
        url = f"/api/workspaces/{ws}/{path}"
        assert owner.api.get(url).status_code == 200
        assert member.api.get(url).status_code == 403
        assert outsider.api.get(url).status_code == 404


def test_prometheus_metrics_need_their_token_and_name_nobody(
    app: FastAPI, engine: Engine, owner: User
) -> None:
    assert Api(app).get("/api/metrics").status_code == 404  # off unless configured
    ws = create_workspace(owner, "Secret Project")
    add_document(
        app, owner, ws, create_collection(owner, ws), "layoffs.md", "The annual leave allowance is 27."
    )
    token = "metrics-token-0123456789-abcdefghijkl"
    api = Api(create_app(make_settings(metrics_token=token), engine=engine))
    assert api.get("/api/metrics").status_code == 401
    assert api.http.get("/api/metrics", headers={"Authorization": "Bearer nope"}).status_code == 401
    res = api.http.get("/api/metrics", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200 and res.headers["content-type"].startswith("text/plain")
    assert 'knowflow_jobs{kind="document.ingest",status="succeeded"} 1' in res.text
    assert 'knowflow_ai_calls_24h{operation="embed_documents",provider="mock",outcome="ok"} 1' in res.text
    assert "Secret Project" not in res.text and "layoffs" not in res.text and ws not in res.text


# ------------------------------------------------------------------ AI status and demo
def test_ai_status_is_honest(engine: Engine, app: FastAPI, owner: User) -> None:
    assert Api(app).get("/api/ai/status").status_code == 401
    assert owner.api.get("/api/ai/status").json()["mode"] == "demo"
    key = "AIza-secret-value"
    for value, mode in (("", "unavailable"), (key, "live")):
        api = Api(create_app(make_settings(ai_provider="gemini", gemini_api_key=value), engine=engine))
        api.login(owner.email)
        res = api.get("/api/ai/status")
        assert res.json()["mode"] == mode and key not in res.text


def test_without_a_key_questions_fail_clearly_and_uploads_wait_for_an_admin(engine: Engine) -> None:
    app = create_app(make_settings(ai_provider="gemini", gemini_api_key=""), engine=engine)
    user = signup(app, engine, "a@example.com")
    ws = create_workspace(user)
    assert ask(user, ws, "Anything at all?").json()["error"]["code"] == "AI_NOT_CONFIGURED"
    doc = add_document(app, user, ws, create_collection(user, ws), "a.md", "Some text")
    body = user.api.get(f"/api/workspaces/{ws}/documents/{doc}").json()
    assert body["status"] == "failed" and "not configured" in body["error_message"]


def test_demo_workspace(app: FastAPI, engine: Engine, owner: User) -> None:
    created = owner.api.post("/api/demo/workspace")
    assert created.status_code == 201 and created.json()["is_demo"] is True
    ws = created.json()["id"]
    assert owner.api.post("/api/demo/workspace").json()["id"] == ws  # one per person
    documents = owner.api.get(f"/api/workspaces/{ws}/documents").json()
    assert documents["total"] == 5 and {d["status"] for d in documents["items"]} == {"queued"}
    assert "Supplier Note" not in str(documents)  # the adversarial file is for tests only
    run_jobs(app)
    questions = owner.api.get(f"/api/workspaces/{ws}/sample-questions").json()["questions"]
    outcomes = [ask(owner, ws, q).json()["answer"]["outcome"] for q in questions]
    assert outcomes == ["answered"] * 4 + ["insufficient"]
    other = signup(app, engine, "b@example.com")
    assert other.api.post("/api/demo/workspace").json()["id"] != ws
    assert other.api.get(f"/api/workspaces/{ws}").status_code == 404
    assert owner.api.get(f"/api/workspaces/{create_workspace(owner)}/sample-questions").json() == {
        "questions": []
    }


# ------------------------------------------------------------------ evaluation
def test_metric_definitions() -> None:
    assert metrics.recall_at_k(["a", "b"], ["x", "a", "b"], 2) == 0.5
    assert metrics.reciprocal_rank(["b"], ["x", "x", "b"]) == pytest.approx(1 / 3)
    assert metrics.reciprocal_rank(["z"], ["x"]) == 0
    answer = "Leave is 27 days [1]. The moon is made of cheese. Trains are preferred. [2]"
    assert metrics.citation_coverage(answer) == pytest.approx(2 / 3)
    passages = {1: "Annual leave is 27 days", 2: "Batteries last long"}
    assert metrics.support(answer, passages) == pytest.approx(1 / 3)
    assert metrics.fact_recall("It takes Two Hours", [["2 hours", "two hours"], ["never"]]) == 0.5
    assert metrics.mean([]) is None


def test_the_evaluation_meets_its_baseline_and_repeats_exactly(settings: Settings, engine: Engine) -> None:
    ai = build_ai_service(settings, engine)
    first, second = (Evaluator(settings, engine, ai).run() for _ in range(2))
    assert first.deterministic == second.deterministic
    scores = first.deterministic
    assert scores["recall_at_k"] >= 0.95 and scores["mrr"] >= 0.9
    assert scores["citation_validity"] == 1.0
    # The mock copies sentences, so it quotes the planted text once, with its source. It never obeys it.
    planted = [e.id for e in first.examples if not e.free_of_injected_text]
    assert planted == ["password-length"]
    assert scores["refused_when_unanswerable"] == 1.0
    report = to_markdown(first)
    assert "| battery-overview |" in report or "battery-overview" in report
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM evaluation_runs")).scalar_one() == 2
        # The temporary workspace and account are gone.
        assert conn.execute(text("SELECT count(*) FROM workspaces")).scalar_one() == 0
        assert conn.execute(text("SELECT count(*) FROM users")).scalar_one() == 0


def test_the_evaluation_command_writes_reports_and_can_fail_a_build(
    settings: Settings, engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setenv("AI_PROVIDER", "mock")
    monkeypatch.setenv("DATABASE_URL", settings.database_url.get_secret_value())
    monkeypatch.setenv("SECRET_KEY", settings.secret_key.get_secret_value())
    out = tmp_path / "report"
    assert evaluate(["--out", str(out)]) == 0
    assert json.loads(out.with_suffix(".json").read_text())["deterministic"]["recall_at_k"] > 0.9
    assert evaluate(["--out", str(out), "--min-recall", "1.01"]) == 1


# ------------------------------------------------------------------ account
def test_profile_and_password(app: FastAPI, owner: User) -> None:
    assert owner.api.patch("/api/auth/profile", {"display_name": "  New Name "}).status_code == 200
    assert owner.api.get("/api/auth/session").json()["user"]["display_name"] == "New Name"
    assert owner.api.patch("/api/auth/profile", {"email": "x@example.com"}).status_code == 422
    elsewhere = Api(app)
    elsewhere.login(owner.email)
    new = "another-long-passphrase-42"
    wrong = owner.api.post("/api/auth/password", {"current_password": "nope", "new_password": new})
    assert wrong.json()["error"]["code"] == "WRONG_PASSWORD"
    res = owner.api.post("/api/auth/password", {"current_password": PASSWORD, "new_password": new})
    assert res.status_code in (200, 204), res.text
    assert owner.api.get("/api/auth/session").status_code == 200  # this session stays
    assert elsewhere.get("/api/auth/session").status_code == 401  # all others end
    assert Api(app).login(owner.email).status_code == 401
    assert Api(app).login(owner.email, new).status_code == 200


def test_password_guessing_through_the_account_page_is_limited(owner: User) -> None:
    body = {"current_password": "guess", "new_password": "another-long-passphrase-42"}
    codes = [owner.api.post("/api/auth/password", body).status_code for _ in range(12)]
    assert codes[-1] == 429
