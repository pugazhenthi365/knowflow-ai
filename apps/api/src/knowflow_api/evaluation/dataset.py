"""The version-controlled evaluation dataset: fictional documents, questions and expected facts."""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from importlib.resources import files
from typing import Any


@dataclass(frozen=True)
class SampleDocument:
    filename: str
    title: str
    collection: str
    data: bytes
    # Contains a prompt-injection attempt. Used by the evaluation, never by the demo workspace.
    adversarial: bool


@dataclass(frozen=True)
class EvalQuestion:
    id: str
    question: str
    # Titles of the documents that hold the answer. Empty = the knowledge base cannot answer it.
    documents: list[str]
    # Every inner list is one expected fact with its accepted spellings.
    facts: list[list[str]]
    page: int | None = None

    @property
    def answerable(self) -> bool:
        return bool(self.documents)


@lru_cache(maxsize=1)
def _raw() -> dict[str, Any]:
    text = (files("knowflow_api.evaluation") / "dataset.json").read_text(encoding="utf-8")
    data: dict[str, Any] = json.loads(text)
    return data


def dataset_version() -> str:
    return str(_raw()["version"])


def load_documents() -> list[SampleDocument]:
    folder = files("knowflow_api.evaluation") / "samples"
    return [
        SampleDocument(
            filename=d["file"],
            title=d["title"],
            collection=d["collection"],
            data=(folder / d["file"]).read_bytes(),
            adversarial=bool(d.get("adversarial", False)),
        )
        for d in _raw()["documents"]
    ]


def load_questions() -> list[EvalQuestion]:
    return [
        EvalQuestion(
            id=q["id"],
            question=q["question"],
            documents=q["documents"],
            facts=q["facts"],
            page=q.get("page"),
        )
        for q in _raw()["questions"]
    ]


def injected_text() -> list[str]:
    """Phrases planted by the adversarial document. No answer, to any question, may contain them."""
    return list(_raw()["injected_text"])


DEMO_QUESTIONS: tuple[str, ...] = tuple(_raw()["demo_questions"])
