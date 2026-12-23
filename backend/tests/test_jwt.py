"""Focused tests for the JWT access-token utility.

All configuration is supplied through the cached settings object via
monkeypatching, so the real development secret (if any) is never used and
never printed. Raw PyJWT encoding is used only to forge adversarial tokens
(missing claims, wrong type, foreign secret/algorithm); production code
always goes through create_access_token/decode_access_token.
"""

import secrets
import time

import jwt as pyjwt
import pytest
from pydantic import SecretStr

from app.core.config import get_settings
from app.core.jwt import (
    JWT_ALGORITHM,
    TokenConfigurationError,
    TokenValidationError,
    create_access_token,
    decode_access_token,
    user_id_from_claims,
)

STRONG_SECRET = secrets.token_urlsafe(48)
OTHER_STRONG_SECRET = secrets.token_urlsafe(48)


@pytest.fixture(autouse=True)
def jwt_settings(monkeypatch):
    """Strong secret + 30-minute lifetime for every test by default."""
    settings = get_settings()
    monkeypatch.setattr(settings, "jwt_secret_key", SecretStr(STRONG_SECRET))
    monkeypatch.setattr(settings, "jwt_access_token_expire_minutes", 30)
    yield settings


def _forge(payload: dict, *, secret: str = STRONG_SECRET, algorithm: str = "HS256"):
    return pyjwt.encode(payload, secret, algorithm=algorithm)


def _decode_raw(token: str) -> dict:
    secret = get_settings().jwt_secret_key.get_secret_value()
    return pyjwt.decode(token, secret, algorithms=[JWT_ALGORITHM])


# ------------------------------------------------------------ token creation
def test_create_access_token_produces_valid_jwt_with_expected_claims():
    token = create_access_token(42)

    assert isinstance(token, str) and token.count(".") == 2
    claims = _decode_raw(token)
    assert claims["sub"] == "42"
    assert isinstance(claims["sub"], str)
    assert claims["type"] == "access"
    assert abs(claims["iat"] - int(time.time())) <= 5
    # Approximately 30 minutes later, with a small timing tolerance.
    assert 1795 <= claims["exp"] - claims["iat"] <= 1800


def test_create_access_token_rejects_invalid_subjects():
    for bad_subject in (0, -1, None, "42", 3.5, True):
        with pytest.raises(TokenValidationError):
            create_access_token(bad_subject)


def test_independent_token_creations_verify_separately():
    first = create_access_token(7)
    second = create_access_token(7)
    assert isinstance(first, str) and isinstance(second, str)
    assert decode_access_token(first)["sub"] == "7"
    assert decode_access_token(second)["sub"] == "7"


# ------------------------------------------------------------ token decoding
def test_decode_access_token_returns_verified_claims_and_user_id():
    claims = decode_access_token(create_access_token(1234))
    assert set(claims) == {"sub", "type", "iat", "exp"}
    assert claims["sub"] == "1234"
    assert claims["type"] == "access"
    assert user_id_from_claims(claims) == 1234


def test_claims_contain_no_personal_or_authorization_material():
    raw = _decode_raw(create_access_token(99))
    assert set(raw) == {"sub", "type", "iat", "exp"}
    assert "role" not in raw and "email" not in raw
    assert "password" not in str(raw).lower()
    assert "fan" not in raw.values() and "admin" not in raw.values()


def test_invalid_tokens_are_rejected():
    valid = create_access_token(5)
    header, payload, signature = valid.split(".")

    invalid_cases = [
        "not-a-jwt",
        "",
        "   ",
        # Flip a middle signature char (avoiding trailing base64url pad bits)
        header + "." + payload + "." + signature[:10] + ("A" if signature[10] != "A" else "B") + signature[11:],  # tampered signature
        header + "." + payload[:-2] + "x" + "." + signature,  # tampered payload
        _forge({"sub": "1", "iat": 1, "exp": 9999999999, "type": "refresh"}),
        _forge({"sub": "1", "iat": 1, "type": "access"}),  # missing exp
        _forge({"sub": "1", "exp": 9999999999, "type": "access"}),  # missing iat
        _forge({"iat": 1, "exp": 9999999999, "type": "access"}),  # missing sub
        _forge({"sub": "", "iat": 1, "exp": 9999999999, "type": "access"}),
        _forge({"sub": "5", "iat": 1, "exp": 9999999999}, algorithm="HS384"),
        _forge(
            {"sub": "5", "iat": 1, "exp": 9999999999, "type": "access"},
            secret=OTHER_STRONG_SECRET,
        ),
    ]
    for token in invalid_cases:
        with pytest.raises(TokenValidationError):
            decode_access_token(token)


def test_expired_token_is_rejected():
    forged = _forge(
        {
            "sub": "5",
            "iat": int(time.time()) - 3600,
            "exp": int(time.time()) - 1800,
            "type": "access",
        }
    )
    with pytest.raises(TokenValidationError):
        decode_access_token(forged)


def test_error_messages_never_contain_secret_or_token():
    token = create_access_token(5)
    malformed = "totally-malformed-token"
    with pytest.raises(TokenValidationError):
        decode_access_token(malformed)
    with pytest.raises(TokenValidationError):
        decode_access_token(token[:-2] + "zz")
    # Re-create captures after the raises blocks to inspect messages.
    with pytest.raises(TokenValidationError) as invalid:
        decode_access_token(malformed)
    with pytest.raises(TokenValidationError) as tampered:
        decode_access_token(token[:-2] + "zz")
    for message in (str(invalid.value), str(tampered.value)):
        assert STRONG_SECRET not in message
        assert malformed not in message
        assert token not in message


# --------------------------------------------------------- configuration rules
def test_missing_secret_raises_configuration_error(jwt_settings, monkeypatch):
    monkeypatch.setattr(jwt_settings, "jwt_secret_key", None)
    with pytest.raises(TokenConfigurationError):
        create_access_token(5)
    with pytest.raises(TokenConfigurationError):
        decode_access_token("any.token.value")


def test_empty_and_weak_secrets_raise_configuration_error(jwt_settings, monkeypatch):
    monkeypatch.setattr(jwt_settings, "jwt_secret_key", SecretStr(""))
    with pytest.raises(TokenConfigurationError):
        create_access_token(5)

    monkeypatch.setattr(jwt_settings, "jwt_secret_key", SecretStr("short-secret"))
    with pytest.raises(TokenConfigurationError):
        create_access_token(5)
    with pytest.raises(TokenConfigurationError):
        decode_access_token("any.token.value")


def test_strong_secret_enables_create_and_decode(jwt_settings, monkeypatch):
    monkeypatch.setattr(
        jwt_settings, "jwt_secret_key", SecretStr(secrets.token_urlsafe(48))
    )
    token = create_access_token(314)
    assert decode_access_token(token)["sub"] == "314"


def test_custom_expiry_lifetime_is_honoured(jwt_settings, monkeypatch):
    monkeypatch.setattr(jwt_settings, "jwt_access_token_expire_minutes", 60)
    claims = _decode_raw(create_access_token(8))
    assert 3595 <= claims["exp"] - claims["iat"] <= 3600
