"""Turning evidence into context, and model output into a verified answer.

The model's text is untrusted. It becomes an answer only if it cites at least one source that
was really supplied. Everything shown about a citation (title, page, excerpt) comes from the
database row of the retrieved chunk, never from the model.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from knowflow_api.ai.text import content_words, sentences
from knowflow_api.rag.prompt import INSUFFICIENT_MARKER, SYSTEM_INSTRUCTION, Source
from knowflow_api.rag.retrieval import Hit, trim_overlap

INSUFFICIENT_ANSWER = (
    "The knowledge base does not contain enough information to answer this question. "
    "Only documents in collections you have access to are searched."
)
MIN_USEFUL_CHARS = 200
EXCERPT_CHARS = 320
_MARKER = re.compile(r"\s?\[(\d{1,2}(?:\s*[,;]\s*\d{1,2})*)\]")
_LEAK_WORDS = 10


@dataclass(frozen=True)
class Citation:
    number: int
    hit: Hit
    excerpt: str


@dataclass(frozen=True)
class Answer:
    text: str
    citations: list[Citation]

    @property
    def grounded(self) -> bool:
        return bool(self.citations)


INSUFFICIENT = Answer(INSUFFICIENT_ANSWER, [])


def build_context(hits: Sequence[Hit], max_chars: int) -> list[tuple[Source, Hit]]:
    """Best evidence first, without repeated overlaps, inside a fixed character budget."""
    context: list[tuple[Source, Hit]] = []
    remaining = max_chars
    for hit in hits:
        text = trim_overlap(hit, [h for _, h in context])
        if len(text) > remaining:
            if remaining < MIN_USEFUL_CHARS:
                break
            text = text[:remaining].rsplit(" ", 1)[0]
        if not text:
            continue
        remaining -= len(text)
        source = Source(len(context) + 1, hit.document_title, text, hit.page_number, hit.section)
        context.append((source, hit))
    return context


def excerpt(content: str, claim: str) -> str:
    """A verbatim part of the chunk around the sentence that best matches the claim."""
    if len(content) <= EXCERPT_CHARS:
        return content
    wanted = set(content_words(claim))
    best, position = -1, 0
    search_from = 0
    for sentence in sentences(content):
        found = content.find(sentence, search_from)
        if found < 0:
            continue
        search_from = found
        overlap = len(wanted & set(content_words(sentence)))
        if overlap > best:
            best, position = overlap, found
    end = min(len(content), position + EXCERPT_CHARS)
    if end < len(content):
        cut = content.rfind(" ", position, end)
        end = cut if cut > position else end
    return content[position:end].strip()


def _leaks_instructions(text: str) -> bool:
    def shingles(value: str) -> set[tuple[str, ...]]:
        words = re.findall(r"[a-z]+", value.lower())
        return {tuple(words[i : i + _LEAK_WORDS]) for i in range(len(words) - _LEAK_WORDS + 1)}

    return bool(shingles(text) & shingles(SYSTEM_INSTRUCTION))


def verify_answer(raw: str, context: Sequence[tuple[Source, Hit]]) -> Answer:
    if INSUFFICIENT_MARKER in raw or _leaks_instructions(raw):
        return INSUFFICIENT
    by_number = {source.number: hit for source, hit in context}
    renumbered: dict[int, int] = {}
    claims: dict[int, list[str]] = {}

    def rewrite(match: re.Match[str]) -> str:
        numbers = [int(n) for n in re.findall(r"\d+", match.group(1))]
        valid = list(dict.fromkeys(n for n in numbers if n in by_number))
        before = _MARKER.sub("", raw[: match.start()])
        claim = (sentences(before) or [""])[-1]
        out = ""
        for number in valid:
            shown = renumbered.setdefault(number, len(renumbered) + 1)
            claims.setdefault(number, []).append(claim)
            out += f"[{shown}]"
        return f" {out}" if out else ""  # a citation of a source that was never supplied is removed

    text = re.sub(r"[ \t]{2,}", " ", _MARKER.sub(rewrite, raw)).strip()
    text = re.sub(r"\] (?=\[)", "]", text)
    if not renumbered or not re.sub(r"\[\d+\]|\W", "", text):
        return INSUFFICIENT
    citations = [
        Citation(shown, by_number[number], excerpt(by_number[number].content, " ".join(claims[number])))
        for number, shown in renumbered.items()
    ]
    return Answer(text, citations)
