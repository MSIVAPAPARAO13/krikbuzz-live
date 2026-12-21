"""Focused tests for the Argon2id password utility.

No database, endpoint or schema changes are exercised here; hashing/verification
is pure and self-contained.
"""

import pytest

from app.core.security import hash_password, verify_password

VALID_PASSWORD = "correct horse battery staple"


def test_valid_password_produces_non_empty_encoded_hash():
    encoded = hash_password(VALID_PASSWORD)
    assert isinstance(encoded, str)
    assert encoded
    assert encoded.startswith("$argon2id$")
    # Encoded hash must fit users.password_hash VARCHAR(255).
    assert len(encoded) <= 255
    # Explicitly configured parameters are embedded in the stored hash.
    assert "m=65536" in encoded and "t=3" in encoded and "p=4" in encoded


def test_original_password_verifies_successfully():
    encoded = hash_password(VALID_PASSWORD)
    assert verify_password(VALID_PASSWORD, encoded) is True


def test_incorrect_password_fails_verification():
    encoded = hash_password(VALID_PASSWORD)
    assert verify_password("totally-wrong-password", encoded) is False


def test_same_password_hashes_differ_due_to_unique_salts():
    first = hash_password(VALID_PASSWORD)
    second = hash_password(VALID_PASSWORD)
    assert first != second
    assert verify_password(VALID_PASSWORD, first) is True
    assert verify_password(VALID_PASSWORD, second) is True


def test_empty_password_is_rejected():
    with pytest.raises(ValueError):
        hash_password("")


def test_whitespace_only_password_is_rejected():
    for candidate in ("   ", "\t", "\n  \t"):
        with pytest.raises(ValueError):
            hash_password(candidate)


def test_leading_and_trailing_spaces_are_preserved():
    padded = "  " + VALID_PASSWORD + "  "
    encoded = hash_password(padded)
    # The exact padded password verifies; the trimmed variant must fail,
    # proving no trimming/normalisation happened anywhere in the path.
    assert verify_password(padded, encoded) is True
    assert verify_password(VALID_PASSWORD, encoded) is False
    embedded = "pass\tword with  spaces"
    encoded_embedded = hash_password(embedded)
    assert verify_password(embedded, encoded_embedded) is True


def test_malformed_stored_hash_returns_false_without_crashing():
    encoded = hash_password(VALID_PASSWORD)
    malformed_candidates = (
        "",
        "not-a-hash",
        "$argon2id$truncated",
        "$argon2id$v=19$m=65536,t=3,p=4$onlysalt",
        encoded[:-6],
        None,
        12345,
    )
    for candidate in malformed_candidates:
        assert verify_password(VALID_PASSWORD, candidate) is False


def test_hash_does_not_contain_plaintext_password():
    encoded = hash_password(VALID_PASSWORD).lower()
    assert VALID_PASSWORD.lower() not in encoded
    assert VALID_PASSWORD.split()[0] not in encoded
    padded = "  unique-secret-1  "
    assert padded.strip() not in hash_password(padded).lower()
