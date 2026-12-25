"""Split parsed text into overlapping chunks.

Chunks never cross a page or heading section, so a chunk's page number and section are always
exact. Inside a block, a chunk ends at the best natural break (paragraph, line, sentence, word)
in its last 40%. The next chunk starts ``overlap`` characters earlier, moved to a word start.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from knowflow_api.documents.parsers import Block

_BREAKS = (re.compile(r"\n\n"), re.compile(r"\n"), re.compile(r"[.!?][\"')\]]?\s"), re.compile(r"\s"))


@dataclass(frozen=True)
class Chunk:
    index: int
    text: str
    page_number: int | None
    section: str | None
    char_start: int
    char_end: int

    @property
    def token_estimate(self) -> int:
        return estimate_tokens(self.text)


def estimate_tokens(text: str) -> int:
    """About four characters per token for English. An estimate, only used for budgeting."""
    return (len(text) + 3) // 4


def _end(text: str, start: int, size: int) -> int:
    limit = start + size
    if limit >= len(text):
        return len(text)
    earliest = start + int(size * 0.6)
    for pattern in _BREAKS:
        matches = list(pattern.finditer(text, earliest, limit))
        if matches:
            return matches[-1].end()
    return limit  # one unbroken run of characters


def _next_start(text: str, start: int, end: int, overlap: int) -> int:
    candidate = max(end - overlap, start + 1)
    space = re.search(r"\s", text[candidate:end])
    return candidate + space.end() if space and overlap else end


def chunk_blocks(blocks: list[Block], *, size: int, overlap: int) -> list[Chunk]:
    chunks: list[Chunk] = []
    for block in blocks:
        text, start = block.text, 0
        while start < len(text):
            end = _end(text, start, size)
            piece = text[start:end]
            left = start + len(piece) - len(piece.lstrip())
            right = start + len(piece.rstrip())
            if right > left:
                chunks.append(
                    Chunk(len(chunks), text[left:right], block.page_number, block.section, left, right)
                )
            if end >= len(text):
                break
            start = _next_start(text, start, end, overlap)
    return chunks
