"""Text extraction, normalisation and chunking."""

from __future__ import annotations

import io
from itertools import pairwise

import pymupdf
import pytest
from docx import Document as new_docx
from knowflow_api.documents.chunking import chunk_blocks
from knowflow_api.documents.filetypes import FileKind
from knowflow_api.documents.parsers import Block, DocumentError, normalize_text, parse_document
from knowflow_api.evaluation.dataset import load_documents

SAMPLES = {d.filename: d.data for d in load_documents()}


def _pdf(*pages: str, password: str | None = None) -> bytes:
    pdf = pymupdf.open()
    for content in pages:
        page = pdf.new_page()
        if content:
            page.insert_text((72, 72), content)
    if password:
        return bytes(pdf.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw=password, owner_pw=password))
    return bytes(pdf.tobytes())


def test_pdf_keeps_real_page_numbers() -> None:
    parsed = parse_document(FileKind.PDF, _pdf("First page", "", "Third page"))
    assert parsed.page_count == 3
    assert [(b.page_number, b.text) for b in parsed.blocks] == [(1, "First page"), (3, "Third page")]


def test_sample_pdf_text_is_on_the_expected_page() -> None:
    parsed = parse_document(FileKind.PDF, SAMPLES["pickpal-user-guide.pdf"])
    pages = {b.page_number: b.text for b in parsed.blocks}
    assert "12 kilograms" in pages[1] and "90 minutes" in pages[2] and "E42" in pages[3]


def test_docx_keeps_sections_tables_and_order_without_inventing_pages() -> None:
    parsed = parse_document(FileKind.DOCX, SAMPLES["information-security-policy.docx"])
    assert parsed.page_count is None and all(b.page_number is None for b in parsed.blocks)
    sections = {b.section: b.text for b in parsed.blocks}
    assert "at least 14 characters" in sections["Passwords and sign-in"]
    assert "Confidential | Contracts, salaries | Named people only" in sections["Data classification"]


def test_markdown_sections_ignore_headings_inside_code() -> None:
    source = "Intro\n\n# One\n\nText one\n\n```\n# not a heading\n```\n\n## Two ##\n\nText two"
    parsed = parse_document(FileKind.MARKDOWN, source.encode())
    assert [b.section for b in parsed.blocks] == [None, "One", "Two"]
    assert "# not a heading" in parsed.blocks[1].text


def test_txt_is_one_block() -> None:
    parsed = parse_document(FileKind.TXT, b"Line one\r\nLine two")
    assert parsed.blocks == [Block("Line one\nLine two")]


@pytest.mark.parametrize(
    ("kind", "data", "message"),
    [
        (FileKind.PDF, b"%PDF-1.7 not really", "damaged"),
        (FileKind.PDF, _pdf("secret", password="pw"), "password-protected"),
        (FileKind.PDF, _pdf(""), "No text was found"),
        (FileKind.DOCX, b"PK\x03\x04broken", "damaged"),
        (FileKind.TXT, b" \n ", "no text"),
        (FileKind.MARKDOWN, b"# Only a heading", "no text"),
    ],
)
def test_unusable_files_give_a_clear_permanent_error(kind: FileKind, data: bytes, message: str) -> None:
    with pytest.raises(DocumentError, match=message):
        parse_document(kind, data)


def test_an_empty_word_document_is_refused() -> None:
    buffer = io.BytesIO()
    new_docx().save(buffer)
    with pytest.raises(DocumentError, match="no text"):
        parse_document(FileKind.DOCX, buffer.getvalue())


def test_page_limit() -> None:
    with pytest.raises(DocumentError, match="more than 2 pages"):
        parse_document(FileKind.PDF, _pdf("a", "b", "c"), max_pages=2)


def test_normalisation() -> None:
    raw = "The ofﬁce\u00a0is  open.\r\n\r\n\r\n\r\nReim-\nbursement\u200b and so\u00adon 10² \x07"
    assert normalize_text(raw) == "The office is open.\n\nReimbursement and soon 10²"


# ------------------------------------------------------------------ chunking
def _words(n: int) -> str:
    return " ".join(f"word{i}." if i % 12 == 0 else f"word{i}" for i in range(n))


def test_chunks_cover_all_text_and_overlap() -> None:
    text = _words(600)
    chunks = chunk_blocks([Block(text)], size=500, overlap=80)
    assert len(chunks) > 5 and [c.index for c in chunks] == list(range(len(chunks)))
    covered = 0
    for chunk in chunks:
        assert len(chunk.text) <= 500
        assert text[chunk.char_start : chunk.char_end] == chunk.text  # positions are exact
        assert chunk.char_start <= covered + 1  # no gap
        covered = max(covered, chunk.char_end)
    assert covered == len(text)
    overlaps = [a.char_end - b.char_start for a, b in pairwise(chunks)]
    assert all(0 < o <= 80 for o in overlaps)


def test_chunks_start_at_word_boundaries_and_prefer_sentence_ends() -> None:
    chunks = chunk_blocks([Block(_words(600))], size=500, overlap=80)
    assert all(c.text.startswith("word") for c in chunks)
    assert all(c.text.endswith(".") for c in chunks[:-1])


def test_chunks_never_mix_pages_or_sections() -> None:
    blocks = [Block(_words(100), page_number=1), Block("Short", page_number=2, section="S")]
    chunks = chunk_blocks(blocks, size=300, overlap=50)
    assert {c.page_number for c in chunks[:-1]} == {1}
    assert (chunks[-1].text, chunks[-1].page_number, chunks[-1].section) == ("Short", 2, "S")


@pytest.mark.parametrize("overlap", [0, 50])
def test_text_without_spaces_is_still_split(overlap: int) -> None:
    chunks = chunk_blocks([Block("x" * 1000)], size=200, overlap=overlap)
    assert "".join(c.text for c in chunks) == "x" * 1000
