"""Password hashing with Argon2id.

Production parameters follow the OWASP recommendation for Argon2id (19 MiB memory,
2 iterations, 1 lane): strong against GPU cracking while staying affordable on small
instances. Tests use cheaper parameters so the suite stays fast; hashes record their own
parameters, so ``needs_rehash`` upgrades old hashes transparently at the next login.
"""

from __future__ import annotations

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128

_PRODUCTION = PasswordHasher(time_cost=2, memory_cost=19 * 1024, parallelism=1, type=Type.ID)
_FAST_FOR_TESTS = PasswordHasher(time_cost=1, memory_cost=1024, parallelism=1, type=Type.ID)


class Passwords:
    def __init__(self, *, fast: bool = False) -> None:
        self._hasher = _FAST_FOR_TESTS if fast else _PRODUCTION
        # Verified against when the account does not exist, so a login for an unknown email
        # costs as much time as one for a known email (no user enumeration by timing).
        self._dummy_hash = self._hasher.hash("dummy-password-for-timing-equalisation")

    def hash(self, password: str) -> str:
        return self._hasher.hash(password)

    def verify(self, password_hash: str, password: str) -> bool:
        try:
            return self._hasher.verify(password_hash, password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False

    def needs_rehash(self, password_hash: str) -> bool:
        try:
            return self._hasher.check_needs_rehash(password_hash)
        except InvalidHashError:
            return True

    def burn_time(self, password: str) -> None:
        """Do the same work as a real verification and discard the result."""
        self.verify(self._dummy_hash, password)
