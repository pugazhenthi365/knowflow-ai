"""Uploads are judged by their bytes, not by their name."""

from __future__ import annotations

import io
import uuid
import zipfile

import pytest
from knowflow_api.core.errors import AppError
from knowflow_api.documents.filetypes import FileKind, safe_filename, validate_upload
from knowflow_api.evaluation.dataset import load_documents
from knowflow_api.storage.backends import DatabaseStorage, LocalStorage
from knowflow_api.storage.base import FileMissing, Storage, StorageError
from sqlalchemy import Engine, text

SAMPLES = {d.filename: d.data for d in load_documents()}
PDF = SAMPLES["pickpal-user-guide.pdf"]
DOCX = SAMPLES["information-security-policy.docx"]


def _zip(**entries: bytes) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(name.replace("__", "/"), data)
    return buffer.getvalue()


@pytest.mark.parametrize(
    ("name", "data", "kind"),
    [
        ("guide.pdf", PDF, FileKind.PDF),
        ("GUIDE.PDF", PDF, FileKind.PDF),
        ("policy.docx", DOCX, FileKind.DOCX),
        ("notes.txt", b"Plain notes", FileKind.TXT),
        ("notes.md", b"# Title\n\nText", FileKind.MARKDOWN),
        ("notes.txt", "Größe: 5 €".encode("utf-16"), FileKind.TXT),
        ("notes.txt", "Größe".encode("cp1252"), FileKind.TXT),
    ],
)
def test_supported_files_are_accepted(name: str, data: bytes, kind: FileKind) -> None:
    assert validate_upload(name, data).kind is kind


@pytest.mark.parametrize(
    ("name", "data", "code"),
    [
        ("tool.exe", b"MZ\x90\x00", "UNSUPPORTED_MEDIA_TYPE"),
        ("page.html", b"<script>alert(1)</script>", "UNSUPPORTED_MEDIA_TYPE"),
        ("noextension", b"text", "UNSUPPORTED_MEDIA_TYPE"),
        (None, b"text", "UNSUPPORTED_MEDIA_TYPE"),
        ("fake.pdf", b"just text", "UNSUPPORTED_MEDIA_TYPE"),
        ("fake.docx", PDF, "UNSUPPORTED_MEDIA_TYPE"),
        ("tool.txt", b"MZ\x90\x00\x03\x00", "UNSUPPORTED_MEDIA_TYPE"),
        ("tool.md", b"\x7fELF\x02\x01", "UNSUPPORTED_MEDIA_TYPE"),
        ("really-a-pdf.txt", PDF, "UNSUPPORTED_MEDIA_TYPE"),
        ("binary.txt", bytes(range(1, 32)) * 20, "UNSUPPORTED_MEDIA_TYPE"),
        ("archive.docx", _zip(**{"readme.txt": b"hello"}), "UNSUPPORTED_MEDIA_TYPE"),
        ("broken.docx", b"PK\x03\x04garbage", "INVALID_FILE"),
        ("empty.txt", b"", "INVALID_FILE"),
        ("blank.md", b"  \n\t ", "INVALID_FILE"),
    ],
)
def test_other_files_are_refused(name: str | None, data: bytes, code: str) -> None:
    with pytest.raises(AppError) as error:
        validate_upload(name, data)
    assert error.value.code == code


def test_word_files_with_macros_are_refused() -> None:
    data = _zip(**{"[Content_Types].xml": b"x", "word__document.xml": b"x", "word__vbaProject.bin": b"x"})
    with pytest.raises(AppError, match="macros"):
        validate_upload("macro.docx", data)


def test_decompression_bombs_are_refused() -> None:
    huge = b"\0" * (201 * 1024 * 1024)
    data = _zip(**{"[Content_Types].xml": b"x", "word__document.xml": huge})
    assert len(data) < 1024 * 1024
    with pytest.raises(AppError, match="too large when unpacked"):
        validate_upload("bomb.docx", data)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("../../etc/passwd.txt", "passwd.txt"),
        ("C:\\Users\\me\\plan.pdf", "plan.pdf"),
        ("a\r\nSet-Cookie: x=1.txt", "aSet-Cookie: x=1.txt"),
        ("evil\u202efdp.txt", "evilfdp.txt"),
        ("...", ""),
    ],
)
def test_filenames_are_reduced_to_a_safe_display_name(raw: str, expected: str) -> None:
    assert safe_filename(raw) == expected


def test_long_filenames_keep_their_extension() -> None:
    assert safe_filename("a" * 500 + ".pdf").endswith(".pdf")
    assert len(safe_filename("a" * 500 + ".pdf")) <= 200


# ------------------------------------------------------------------ storage
@pytest.fixture(params=["local", "database"])
def storage(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory, engine: Engine
) -> Storage:
    if request.param == "local":
        return LocalStorage(tmp_path_factory.mktemp("files"))
    return DatabaseStorage(engine)


def test_storage_round_trip(storage: Storage, engine: Engine) -> None:
    key = f"{uuid.uuid4()}/{uuid.uuid4()}"
    assert not storage.exists(key)
    with pytest.raises(FileMissing):
        storage.get(key)
    storage.put(key, b"one")
    storage.put(key, b"two")
    assert storage.exists(key) and storage.get(key) == b"two"
    storage.delete(key)
    storage.delete(key)  # already gone: fine
    assert not storage.exists(key)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM stored_files")).scalar_one() == 0


@pytest.mark.parametrize(
    "key",
    ["../secret", "/etc/passwd", "a/b", "", f"{uuid.uuid4()}/../../x", f"{uuid.uuid4()}/{uuid.uuid4()}\n"],
)
def test_storage_refuses_any_key_the_server_did_not_generate(storage: Storage, key: str) -> None:
    for action in (storage.get, storage.exists, storage.delete, lambda k: storage.put(k, b"x")):
        with pytest.raises(StorageError):
            action(key)
