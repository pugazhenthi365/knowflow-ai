"""Deterministic, offline providers for automated tests and local demos.

They are honest stand-ins, not AI: embeddings are hashed bags of words (texts that share words
are similar), and "generation" copies the best-matching sentences out of the sources in the
prompt and cites them. The UI labels answers produced this way as demo mode.
"""

from __future__ import annotations

import hashlib
import html
import math
import re
from collections.abc import Sequence

from knowflow_api.ai.base import EmbeddingText, GenerationRequest, GenerationResult
from knowflow_api.ai.text import content_words, is_follow_up, overview_subject, sentences
from knowflow_api.documents.chunking import estimate_tokens
from knowflow_api.rag.prompt import INSUFFICIENT_MARKER


class MockEmbeddings:
    name = "mock"
    model = "mock-hashed-words-v1"

    def __init__(self, dimensions: int) -> None:
        self.dimensions = dimensions

    def _embed(self, text: str) -> list[float]:
        vector = [0.0] * self.dimensions
        words = content_words(text) or ["\x00empty"]
        for word in words:
            digest = hashlib.sha256(word.encode()).digest()
            # Two buckets per word make accidental collisions between texts weak.
            for offset in (0, 4):
                bucket = int.from_bytes(digest[offset : offset + 4], "big") % self.dimensions
                vector[bucket] += 1.0 if digest[offset + 8] & 1 else -1.0
        norm = math.sqrt(sum(v * v for v in vector)) or 1.0
        if norm == 1.0 and not any(vector):
            vector[0] = 1.0
        return [v / norm for v in vector]

    def embed_documents(self, items: Sequence[EmbeddingText]) -> list[list[float]]:
        return [self._embed(f"{item.title or ''} {item.text}") for item in items]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


_SOURCE = re.compile(r'<source id="(\d+)"[^>]*>\n(.*?)\n</source>', re.DOTALL)
_QUESTION = re.compile(r"<question>\n(.*?)\n</question>", re.DOTALL)


class MockGeneration:
    name = "mock"
    model = "mock-extractive-v1"

    def generate(self, request: GenerationRequest) -> GenerationResult:
        prompt = request.turns[-1].text
        question_match = _QUESTION.search(prompt)
        question = html.unescape(question_match.group(1)) if question_match else prompt
        wanted = set(content_words(question))
        earlier = [t.text for t in request.turns[:-1] if t.role == "user"]
        if earlier and is_follow_up(question):
            wanted |= set(content_words(earlier[-1]))
        if overview_subject(question) is not None:  # "summary": the start of each source
            openings = [
                f"{found[0]} [{number}]"
                for number, body in _SOURCE.findall(prompt)
                if (found := [s for s in sentences(html.unescape(body)) if s[-1] in ".!?"])
            ]
            if openings:
                return self._result(request, " ".join(openings[:3]))
        scored: list[tuple[float, int, int, str]] = []
        order = 0
        for number, body in _SOURCE.findall(prompt):
            for sentence in sentences(html.unescape(body)):
                order += 1
                overlap = len(wanted & set(content_words(sentence)))
                if overlap:
                    scored.append((overlap / max(len(wanted), 1), -order, int(number), sentence))
        scored.sort(reverse=True)
        best = scored[0][0] if scored else 0.0
        if best < 0.5:
            text = INSUFFICIENT_MARKER
        else:
            chosen = [s for s in scored if s[0] >= best * 0.75][:3]
            text = " ".join(f"{sentence} [{number}]" for _, _, number, sentence in chosen)
        return self._result(request, text)

    def _result(self, request: GenerationRequest, text: str) -> GenerationResult:
        size = estimate_tokens(request.system) + sum(estimate_tokens(t.text) for t in request.turns)
        return GenerationResult(
            text=text, model=self.model, input_tokens=size, output_tokens=estimate_tokens(text)
        )
