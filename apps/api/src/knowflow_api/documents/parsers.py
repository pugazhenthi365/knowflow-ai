"""Text extraction. One parser per format, each returning blocks with their source position.

* PDF (PyMuPDF): one block per page, with its real page number.
* DOCX (python-docx): one block per heading section, tables included in reading order. Word
  files have no fixed pages, so there is no page number.
* Markdown: one block per heading section.
* TXT: a single block.
"""

from __future__ import annotations

import io
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass

import pymupdf
from docx import Document as open_docx
from docx.table import Table
from docx.text.paragraph import Paragraph

from knowflow_api.documents.filetypes import FileKind, decode_text


class DocumentError(Exception):
    """The file itself is the problem; retrying cannot help. The message is shown to the user."""


@dataclass(frozen=True)
class Block:
    text: str
    page_number: int | None = None
    section: str | None = None


@dataclass(frozen=True)
class ParsedDocument:
    blocks: list[Block]
    page_count: int | None


_LIGATURES = str.maketrans({"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl"})


def normalize_text(text: str) -> str:
    """Consistent text for chunking, embeddings and search, keeping paragraph breaks."""
    text = unicodedata.normalize("NFC", text).translate(_LIGATURES)
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\f", "\n\n")
    text = re.sub(r"[\u00a0\u2000-\u200a\u202f\u3000\t]", " ", text)
    # Invisible characters: soft hyphens, zero-width characters, bidi controls, other controls.
    text = "".join(c for c in text if c == "\n" or unicodedata.category(c) not in ("Cc", "Cf", "Co", "Cs"))
    text = re.sub(r"(?<=[a-z])-\n(?=[a-z])", "", text)  # words hyphenated across lines
    text = re.sub(r" {2,}", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _sections(parts: Iterable[tuple[str | None, str]]) -> list[Block]:
    """Group (heading or None, text) parts into one block per heading."""
    blocks: list[Block] = []
    section: str | None = None
    lines: list[str] = []

    def flush() -> None:
        text = normalize_text("\n\n".join(lines))
        if text:
            blocks.append(Block(text=text, section=section[:300] if section else None))
        lines.clear()

    for heading, text in parts:
        if heading is not None:
            flush()
            section = normalize_text(heading).replace("\n", " ") or None
        elif text.strip():
            lines.append(text)
    flush()
    return blocks


def _parse_pdf(data: bytes, max_pages: int) -> ParsedDocument:
    try:
        pdf = pymupdf.open(stream=data, filetype="pdf")
    except Exception:
        raise DocumentError("The PDF is damaged and cannot be opened.") from None
    with pdf:
        if pdf.needs_pass:
            raise DocumentError("The PDF is password-protected. Upload an unprotected copy.")
        if pdf.page_count == 0:
            raise DocumentError("The PDF is damaged and cannot be opened.")
        if pdf.page_count > max_pages:
            raise DocumentError(f"The PDF has more than {max_pages} pages.")
        blocks = []
        for number in range(pdf.page_count):
            try:
                text = normalize_text(str(pdf[number].get_text("text", sort=True)))
            except Exception:
                raise DocumentError(f"Page {number + 1} of the PDF could not be read.") from None
            if text:
                blocks.append(Block(text=text, page_number=number + 1))
        if not blocks:
            raise DocumentError("No text was found. Scanned PDFs without a text layer are not supported.")
        return ParsedDocument(blocks=blocks, page_count=pdf.page_count)


def _docx_table(table: Table) -> str:
    rows = []
    for row in table.rows:
        cells: list[str] = []
        for cell in row.cells:
            text = " ".join(cell.text.split())
            if text and (not cells or cells[-1] != text):  # merged cells repeat their text
                cells.append(text)
        if cells:
            rows.append(" | ".join(cells))
    return "\n".join(rows)


def _parse_docx(data: bytes) -> ParsedDocument:
    try:
        document = open_docx(io.BytesIO(data))
        parts: list[tuple[str | None, str]] = []
        for item in document.iter_inner_content():
            if isinstance(item, Paragraph):
                style = (item.style.name or "") if item.style is not None else ""
                if style.startswith("Heading") or style == "Title":
                    if item.text.strip():
                        parts.append((item.text, ""))
                else:
                    parts.append((None, item.text))
            else:
                parts.append((None, _docx_table(item)))
    except Exception:
        raise DocumentError("The Word document is damaged and cannot be read.") from None
    return ParsedDocument(blocks=_sections(parts), page_count=None)


_HEADING = re.compile(r"^ {0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
_FENCE = re.compile(r"^ {0,3}(```|~~~)")


def _parse_markdown(text: str) -> ParsedDocument:
    parts: list[tuple[str | None, str]] = []
    body: list[str] = []
    in_code = False
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if _FENCE.match(line):
            in_code = not in_code
        heading = None if in_code else _HEADING.match(line)
        if heading:
            parts.append((None, "\n".join(body)))
            body = []
            parts.append((heading.group(2), ""))
        else:
            body.append(line)
    parts.append((None, "\n".join(body)))
    return ParsedDocument(blocks=_sections(parts), page_count=None)


def parse_document(kind: FileKind, data: bytes, *, max_pages: int = 1000) -> ParsedDocument:
    if kind is FileKind.PDF:
        return _parse_pdf(data, max_pages)
    if kind is FileKind.DOCX:
        parsed = _parse_docx(data)
    else:
        try:
            text = decode_text(data)
        except ValueError:
            raise DocumentError("The file is not plain text.") from None
        if kind is FileKind.MARKDOWN:
            parsed = _parse_markdown(text)
        else:
            normalized = normalize_text(text)
            parsed = ParsedDocument([Block(normalized)] if normalized else [], None)
    if not parsed.blocks:
        raise DocumentError("The document contains no text.")
    return parsed
