"""Upload validation: decide what a file really is from its bytes.

The extension only says what the user claims. The content must match it, and nothing in the
file is ever executed: macro-enabled Office files, archives posing as DOCX, and binaries renamed
to .txt are refused.
"""

from __future__ import annotations

import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass
from enum import StrEnum

from knowflow_api.core.errors import AppError


class FileKind(StrEnum):
    PDF = "pdf"
    DOCX = "docx"
    TXT = "txt"
    MARKDOWN = "markdown"


CONTENT_TYPES: dict[FileKind, str] = {
    FileKind.PDF: "application/pdf",
    FileKind.DOCX: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    FileKind.TXT: "text/plain; charset=utf-8",
    FileKind.MARKDOWN: "text/markdown; charset=utf-8",
}
KIND_BY_CONTENT_TYPE = {value: key for key, value in CONTENT_TYPES.items()}
_EXTENSIONS = {
    "pdf": FileKind.PDF,
    "docx": FileKind.DOCX,
    "txt": FileKind.TXT,
    "md": FileKind.MARKDOWN,
    "markdown": FileKind.MARKDOWN,
}
# Limits against decompression bombs.
_MAX_ZIP_ENTRIES = 5_000
_MAX_UNZIPPED_BYTES = 200 * 1024 * 1024


@dataclass(frozen=True)
class ValidatedFile:
    kind: FileKind
    content_type: str
    filename: str


def _unsupported(message: str) -> AppError:
    return AppError(415, "UNSUPPORTED_MEDIA_TYPE", message)


def _corrupt(message: str) -> AppError:
    return AppError(422, "INVALID_FILE", message)


def safe_filename(raw: str | None) -> str:
    """The display name of an upload: last path component, no control characters, bounded length."""
    name = re.split(r"[/\\]", raw or "")[-1]
    name = "".join(c for c in unicodedata.normalize("NFC", name) if unicodedata.category(c)[0] != "C")
    name = name.strip().strip(".").strip()
    if len(name) > 200:
        stem, dot, extension = name.rpartition(".")
        name = f"{stem[:180]}{dot}{extension[:19]}" if dot else name[:200]
    return name


def decode_text(data: bytes) -> str:
    """Decode a text file, or raise ``ValueError`` if the bytes are not plain text."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = data.decode("utf-16")
    else:
        if b"\x00" in data:
            raise ValueError("binary data")
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252")  # older Windows editors; undefined bytes still fail
    control = sum(1 for c in text if unicodedata.category(c) == "Cc" and c not in "\t\n\r\f")
    if control > len(text) * 0.001:
        raise ValueError("binary data")
    return text


def _check_docx(data: bytes) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            names = {entry.filename for entry in entries}
    except (zipfile.BadZipFile, ValueError, NotImplementedError, OSError):
        raise _corrupt("The Word document is damaged and cannot be opened.") from None
    if len(entries) > _MAX_ZIP_ENTRIES or sum(e.file_size for e in entries) > _MAX_UNZIPPED_BYTES:
        raise _corrupt("The Word document is too large when unpacked.")
    if "[Content_Types].xml" not in names or "word/document.xml" not in names:
        raise _unsupported("The file is not a Word (.docx) document.")
    if any(name.lower().endswith("vbaproject.bin") for name in names):
        raise _unsupported("Word documents that contain macros are not accepted.")


def validate_upload(raw_filename: str | None, data: bytes) -> ValidatedFile:
    filename = safe_filename(raw_filename)
    extension = filename.rpartition(".")[2].lower() if "." in filename else ""
    kind = _EXTENSIONS.get(extension)
    if kind is None:
        raise _unsupported("Only PDF, DOCX, TXT and Markdown files can be uploaded.")
    if not data.strip():
        raise _corrupt("The file is empty.")
    if kind is FileKind.PDF:
        if b"%PDF-" not in data[:1024]:
            raise _unsupported("The file is not a PDF document.")
    elif kind is FileKind.DOCX:
        if not data.startswith(b"PK"):
            raise _unsupported("The file is not a Word (.docx) document.")
        _check_docx(data)
    else:
        if data.startswith((b"%PDF-", b"PK\x03\x04", b"MZ", b"\x7fELF")):
            raise _unsupported("The file content does not match its extension.")
        try:
            decode_text(data)
        except ValueError:
            raise _unsupported("The file is not plain text.") from None
    return ValidatedFile(kind=kind, content_type=CONTENT_TYPES[kind], filename=filename)
