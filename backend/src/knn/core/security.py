"""Password hashing (Argon2id), OTP generation, and JWT token helpers."""

from datetime import datetime, timedelta, timezone
import hashlib
import secrets
from uuid import uuid4

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
import jwt

from knn.core.config import settings
from knn.core.errors import AppError

_password_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    if not password_hash or password_hash == "!":
        return False
    try:
        return _password_hasher.verify(password_hash, password)
    except (VerifyMismatchError, Exception):
        return False


def hash_secret(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def generate_otp_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def generate_opaque_token() -> str:
    return secrets.token_urlsafe(48)


def create_access_token(*, user_id: str, role: str, session_id: str) -> tuple[str, str, int]:
    """Return (encoded_jwt, jti, expires_in_seconds)."""
    now = datetime.now(timezone.utc)
    expires_delta = timedelta(minutes=settings.access_token_minutes)
    exp = now + expires_delta
    jti = str(uuid4())
    payload = {
        "sub": user_id,
        "role": role,
        "sid": session_id,
        "jti": jti,
        "typ": "access",
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    token = jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)
    return token, jti, int(expires_delta.total_seconds())


def decode_access_token(token: str) -> dict:
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except jwt.ExpiredSignatureError:
        raise AppError(401, "unauthorized", "Phiên đăng nhập đã hết hạn.") from None
    except jwt.InvalidTokenError:
        raise AppError(401, "unauthorized", "Token xác thực không hợp lệ.") from None
    if payload.get("typ") != "access" or not payload.get("sub") or not payload.get("jti"):
        raise AppError(401, "unauthorized", "Token xác thực không hợp lệ.")
    return payload
