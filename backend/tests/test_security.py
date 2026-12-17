import time

import jwt

from app.config import get_settings
from app.security import create_access_token, decode_access_token, hash_password, verify_password


def test_password_hash_roundtrip():
    stored = hash_password("s3cret-password")
    assert stored.startswith("scrypt$")
    assert verify_password("s3cret-password", stored)
    assert not verify_password("wrong-password", stored)


def test_password_hashes_are_salted():
    assert hash_password("same") != hash_password("same")


def test_verify_rejects_malformed_hash():
    assert not verify_password("x", "not-a-hash")
    assert not verify_password("x", "bcrypt$1$2$3$4$5")


def test_token_roundtrip():
    assert decode_access_token(create_access_token("42")) == "42"


def test_expired_token_is_rejected():
    token = create_access_token("42", expires_minutes=-1)
    assert decode_access_token(token) is None


def test_tampered_or_foreign_token_is_rejected():
    forged = jwt.encode({"sub": "42", "exp": time.time() + 60}, "another-secret-another-secret-123", algorithm="HS256")
    assert decode_access_token(forged) is None
    assert decode_access_token("garbage") is None


def test_token_without_expiry_is_rejected():
    no_exp = jwt.encode({"sub": "42"}, get_settings().secret_key, algorithm="HS256")
    assert decode_access_token(no_exp) is None
