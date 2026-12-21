"""Argon2id password hashing and verification.

Design rules enforced here:

- Algorithm: Argon2id via the maintained ``argon2-cffi`` library, with an
  explicitly configured hasher (parameters below). Argon2id is the OWASP
  recommended password hashing choice; MD5/SHA-1/plain SHA-256 are never
  used for password storage.
- Salts: the library generates a unique cryptographically secure random salt
  for every hash; this module never invents, reuses or parses salts itself.
- Storage: ``hash_password`` returns argon2-cffi's complete encoded hash
  (``$argon2id$v=19$m=65536,t=3,p=4$<salt>$<digest>``), which embeds the
  algorithm identifier, version, cost parameters, salt and digest so future
  verification is self-describing. It fits the ``users.password_hash``
  VARCHAR(255) column.
- Password handling: values are never trimmed, lowercased or otherwise
  normalised; empty or whitespace-only passwords are rejected here as a
  second line of defence behind the Pydantic request schemas. Passwords and
  hashes are never logged and never echoed in exception messages.
- Verification is one-way: there is no decryption path. A wrong password or a
  malformed/foreign stored hash returns ``False`` instead of raising, so a
  login flow can never crash on bad stored data.

Out of scope (later phases): signup/login services, JWT creation/validation,
authentication dependencies and authorization.
"""

from argon2 import PasswordHasher
from argon2.exceptions import (
    InvalidHashError,
    VerificationError,
    VerifyMismatchError,
)

# Deliberate Argon2id configuration (RFC 9106 "second recommended option"
# cost profile): 64 MiB memory, 3 iterations, 4 lanes, 32-byte digest,
# 16-byte salt. Raising any of these re-hashes future passwords only;
# existing hashes remain verifiable because parameters are encoded in the
# stored hash.
_password_hasher = PasswordHasher(
    time_cost=3,
    memory_cost=65536,
    parallelism=4,
    hash_len=32,
    salt_len=16,
)


def hash_password(password: str) -> str:
    """Return the complete encoded Argon2id hash for the password.

    Raises:
        ValueError: when the password is empty or whitespace-only. The
            message deliberately contains no password material.
    """
    if not password or not password.strip():
        raise ValueError("password must not be empty or whitespace-only")
    # argon2-cffi generates the unique salt and raises its own exceptions for
    # invalid input lengths; nothing here logs or transforms the password.
    return _password_hasher.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Return True only when the plain password matches the stored hash.

    Malformed or foreign stored hashes and wrong passwords return False;
    verification never raises into the login flow.
    """
    try:
        _password_hasher.verify(hashed_password, plain_password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False
    except (TypeError, ValueError, AttributeError):
        # Non-string/None inputs (including malformed stored values that
        # cannot even be encoded) must degrade to a failed verification
        # rather than propagate into request handling.
        return False
    return True
