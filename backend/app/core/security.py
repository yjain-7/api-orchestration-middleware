from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID
import jwt
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher
from app.core.config import settings


pwd_hash = PasswordHash((Argon2Hasher(),))


def hash_password(password: str) -> str:
    return pwd_hash.hash(password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    return pwd_hash.verify(plain_password, password_hash)


def create_access_token(
    user_id: UUID | str,
    org_id: UUID | str,
    role: str,
    expires_delta: timedelta | None = None,
) -> str:
    now = datetime.now(timezone.utc)
    expire = now + (expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES))
    payload = {
        "sub": str(user_id),
        "org_id": str(org_id),
        "role": str(role),
        "exp": expire,
        "iat": now,
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def decode_access_token(token: str) -> dict[str, Any]:
    return jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])


def generate_org_api_key() -> tuple[str, str, str]:
    prefix = secrets.token_hex(4)
    secret = secrets.token_hex(16)
    full_key = f"orch_live_{prefix}_{secret}"
    key_hash = hashlib.sha256(full_key.encode("utf-8")).hexdigest()
    return full_key, f"orch_live_{prefix}", key_hash


def hash_org_api_key(full_key: str) -> str:
    return hashlib.sha256(full_key.encode("utf-8")).hexdigest()


def extract_org_api_key_prefix(full_key: str) -> str | None:
    if not full_key.startswith("orch_live_"):
        return None
    parts = full_key.split("_")
    if len(parts) != 4 or not parts[2] or not parts[3]:
        return None
    return f"orch_live_{parts[2]}"


def verify_org_api_key(full_key: str, expected_hash: str) -> bool:
    return hmac.compare_digest(hash_org_api_key(full_key), expected_hash)
