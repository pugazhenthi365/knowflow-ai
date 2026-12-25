"""Storage backends: a local directory, or a PostgreSQL table."""

from __future__ import annotations

import os
import secrets
from pathlib import Path

from sqlalchemy import Engine, delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from knowflow_api.core.config import Settings
from knowflow_api.models import StoredFile
from knowflow_api.storage.base import FileMissing, Storage, StorageError, check_key


class LocalStorage:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()

    def _path(self, key: str) -> Path:
        path = (self.root / check_key(key)).resolve()
        if not path.is_relative_to(self.root):  # defence in depth, e.g. a symlinked directory
            raise StorageError("invalid storage key")
        return path

    def put(self, key: str, data: bytes) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Write to a temporary file and rename, so readers never see half a file.
        temporary = path.with_name(f"{path.name}.{secrets.token_hex(4)}.tmp")
        try:
            temporary.write_bytes(data)
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)

    def get(self, key: str) -> bytes:
        try:
            return self._path(key).read_bytes()
        except FileNotFoundError:
            raise FileMissing("stored file not found") from None

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)


class DatabaseStorage:
    """Bytes in the ``stored_files`` table. Uses its own short transactions."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def put(self, key: str, data: bytes) -> None:
        statement = insert(StoredFile).values(key=check_key(key), data=data)
        with Session(self.engine) as db:
            db.execute(statement.on_conflict_do_update(index_elements=["key"], set_={"data": data}))
            db.commit()

    def get(self, key: str) -> bytes:
        with Session(self.engine) as db:
            data = db.scalar(select(StoredFile.data).where(StoredFile.key == check_key(key)))
        if data is None:
            raise FileMissing("stored file not found")
        return data

    def exists(self, key: str) -> bool:
        with Session(self.engine) as db:
            return db.scalar(select(StoredFile.key).where(StoredFile.key == check_key(key))) is not None

    def delete(self, key: str) -> None:
        with Session(self.engine) as db:
            db.execute(delete(StoredFile).where(StoredFile.key == check_key(key)))
            db.commit()


def build_storage(settings: Settings, engine: Engine) -> Storage:
    if settings.storage_backend == "database":
        return DatabaseStorage(engine)
    return LocalStorage(settings.storage_dir)
