"""Random secrets for cookies and emailed links. Only SHA-256 hashes are ever stored."""

from __future__ import annotations

import hashlib
import secrets


def new_token() -> tuple[str, str]:
    """Return ``(raw, sha256_hex)``. 32 random bytes = 256 bits of entropy."""
    raw = secrets.token_urlsafe(32)
    return raw, hash_token(raw)


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()
