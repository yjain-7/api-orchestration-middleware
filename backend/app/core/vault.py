from __future__ import annotations

import json
import os
from typing import Any
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from app.core.config import settings


NONCE_SIZE = 12


def encrypt_bytes(plaintext: bytes, key: bytes | None = None) -> bytes:
    resolved_key = key if key is not None else settings.encryption_key_bytes
    aesgcm = AESGCM(resolved_key)
    nonce = os.urandom(NONCE_SIZE)
    return nonce + aesgcm.encrypt(nonce, plaintext, None)


def decrypt_bytes(blob: bytes, key: bytes | None = None) -> bytes:
    resolved_key = key if key is not None else settings.encryption_key_bytes
    if len(blob) <= NONCE_SIZE:
        raise ValueError("Invalid encrypted blob length")
    aesgcm = AESGCM(resolved_key)
    return aesgcm.decrypt(blob[:NONCE_SIZE], blob[NONCE_SIZE:], None)


def encrypt_json(payload: dict[str, Any], key: bytes | None = None) -> tuple[bytes, str]:
    plaintext = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return encrypt_bytes(plaintext, key), settings.ENCRYPTION_KEY_ID


def decrypt_json(blob: bytes, key: bytes | None = None) -> dict[str, Any]:
    plaintext = decrypt_bytes(blob, key)
    return json.loads(plaintext.decode("utf-8"))
