"""Deterministic evaluation metrics: pure functions, no AI involved.

They measure observable properties. They do not prove that an answer is true:

* ``support`` checks that a sentence's words occur in the passage it cites. A sentence that reuses
  the words but changes the meaning still passes; a correct paraphrase can fail.
* ``fact_recall`` looks for expected strings and accepts only the spellings listed in the dataset.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from knowflow_api.ai.text import coverage, sentences

SUPPORT_THRESHOLD = 0.6
_CITATION = re.compile(r"\[(\d+)\]")


def recall_at_k(expected: Sequence[str], ranked: Sequence[str], k: int) -> float:
    """Share of the expected documents found among the top ``k`` results."""
    return len(set(expected) & set(ranked[:k])) / len(set(expected))


def reciprocal_rank(expected: Sequence[str], ranked: Sequence[str]) -> float:
    """1 / position of the first expected document; 0 if it is missing."""
    return next((1 / i for i, title in enumerate(ranked, 1) if title in expected), 0.0)


def cited_sentences(answer: str) -> list[tuple[str, list[int]]]:
    """Sentences of an answer with the citation numbers attached to each."""
    # "Text. [1]" and "Text [1]." both attach the citation to the sentence before it.
    joined = re.sub(r"([.!?])\s*((?:\[\d+\])+)", r" \2\1", answer)
    result = []
    for sentence in sentences(joined):
        numbers = [int(n) for n in _CITATION.findall(sentence)]
        plain = re.sub(r"\s+([.!?])", r"\1", _CITATION.sub("", sentence)).strip()
        if re.search(r"\w", plain):
            result.append((plain, numbers))
    return result


def citation_coverage(answer: str) -> float:
    """Share of answer sentences that carry at least one citation."""
    parts = cited_sentences(answer)
    return sum(1 for _, numbers in parts if numbers) / len(parts) if parts else 0.0


def support(answer: str, passages: dict[int, str]) -> float:
    """Share of sentences whose content words mostly occur in the passages they cite."""
    parts = cited_sentences(answer)
    if not parts:
        return 0.0
    supported = sum(
        1
        for sentence, numbers in parts
        if numbers and coverage(sentence, " ".join(passages.get(n, "") for n in numbers)) >= SUPPORT_THRESHOLD
    )
    return supported / len(parts)


def fact_recall(answer: str, facts: Sequence[Sequence[str]]) -> float:
    """Share of the expected facts present in the answer."""
    text = answer.lower()
    return sum(1 for spellings in facts if any(s.lower() in text for s in spellings)) / len(facts)


def mean(values: Sequence[float]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None
