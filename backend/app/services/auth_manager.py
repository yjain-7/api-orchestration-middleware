from __future__ import annotations

import asyncio
import base64
import copy
import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.vault import decrypt_json, encrypt_json
from app.data.credential_repository import CredentialRepository
from app.data.dataclasses import CachedToken
from app.models.base import utc_now
from app.models.credential import ApiCredential
from app.models.enums import AuthType
from app.schemas.payload_structure import CredentialInjectRule, CredentialSpec

_token_cache: dict[UUID, CachedToken] = {}
_locks: dict[UUID, asyncio.Lock] = {}


def clear_memory_cache() -> None:
    _token_cache.clear()
    _locks.clear()


def _ensure_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _render_secrets(template_str: str, secrets: dict[str, Any], extra: dict[str, str] | None = None) -> str:
    rendered = template_str
    if extra:
        for k, v in extra.items():
            rendered = rendered.replace(f"{{{{{k}}}}}", v)
    for k, v in secrets.items():
        rendered = rendered.replace(f"{{{{secret.{k}}}}}", str(v))
    return rendered


def _inject_value(
    rule: CredentialInjectRule,
    value: str,
    query: dict[str, Any],
    headers: dict[str, str],
    body: Any,
) -> None:
    if rule.in_ == "header":
        headers[rule.name] = value
    elif rule.in_ == "query":
        query[rule.name] = value
    elif rule.in_ == "body" and isinstance(body, dict):
        body[rule.name] = value


class AuthManager:
    def __init__(self, http_client: httpx.AsyncClient | None = None) -> None:
        self._http_client = http_client

    async def get_or_refresh_token(
        self,
        db: AsyncSession,
        credential: ApiCredential,
        force_refresh: bool = False,
    ) -> CachedToken:
        repo = CredentialRepository(db)
        spec = CredentialSpec.validate_credential_spec(credential.auth_type, credential.payload_structure)
        now = utc_now()
        buffer = timedelta(seconds=spec.refresh_buffer_sec)

        # Tier 1: In-memory cache
        if not force_refresh:
            cached = _token_cache.get(credential.id)
            if cached and now < _ensure_utc(cached.expires_at) - buffer:
                return cached

        # Tier 2: Database row
        if not force_refresh:
            row = await repo.get_token(credential.id)
            if row and now < _ensure_utc(row.expires_at) - buffer:
                decrypted = decrypt_json(row.encrypted_token)
                cached = CachedToken(
                    token=str(decrypted["access_token"]),
                    token_type=row.token_type,
                    expires_at=_ensure_utc(row.expires_at),
                )
                _token_cache[credential.id] = cached
                return cached

        # Tier 3: Refresh under per-credential lock (+ Postgres advisory lock when on Postgres)
        lock = _locks.setdefault(credential.id, asyncio.Lock())
        async with lock:
            now = utc_now()
            if not force_refresh:
                cached = _token_cache.get(credential.id)
                if cached and now < _ensure_utc(cached.expires_at) - buffer:
                    return cached

            await repo.acquire_pg_advisory_lock(credential.id)

            row = await repo.get_token(credential.id)
            if not force_refresh and row and now < _ensure_utc(row.expires_at) - buffer:
                decrypted = decrypt_json(row.encrypted_token)
                cached = CachedToken(
                    token=str(decrypted["access_token"]),
                    token_type=row.token_type,
                    expires_at=_ensure_utc(row.expires_at),
                )
                _token_cache[credential.id] = cached
                return cached

            secrets = decrypt_json(credential.encrypted_secrets)
            token_req = spec.token_request
            assert token_req is not None and spec.extract is not None

            rendered_url = _render_secrets(token_req.url, secrets)
            rendered_headers = {k: _render_secrets(v, secrets) for k, v in token_req.headers.items()}
            rendered_body = {
                k: (_render_secrets(v, secrets) if isinstance(v, str) else v)
                for k, v in token_req.body.items()
            }

            client = self._http_client or httpx.AsyncClient(timeout=10.0)
            try:
                resp = await client.request(
                    method=token_req.method,
                    url=rendered_url,
                    headers=rendered_headers,
                    json=rendered_body if rendered_body else None,
                )
                if not (200 <= resp.status_code < 300):
                    await repo.record_token_error(credential.id, f"HTTP {resp.status_code}")
                    raise RuntimeError(f"Token refresh failed with status {resp.status_code}")

                payload = resp.json()
                token_val = self._get_nested_value(payload, spec.extract.token)
                if not token_val:
                    raise RuntimeError(f"Token field '{spec.extract.token}' missing in response")
                token_str = str(token_val)

                ttl_sec = spec.default_ttl_sec
                if spec.extract.expires_in:
                    raw_ttl = self._get_nested_value(payload, spec.extract.expires_in)
                    if raw_ttl is not None:
                        ttl_sec = int(raw_ttl)

                fetched_at = utc_now()
                expires_at = fetched_at + timedelta(seconds=ttl_sec)
                encrypted_blob, _ = encrypt_json({"access_token": token_str})

                await repo.upsert_token(
                    credential_id=credential.id,
                    org_id=credential.org_id,
                    encrypted_token=encrypted_blob,
                    token_type="Bearer",
                    fetched_at=fetched_at,
                    expires_at=expires_at,
                )

                cached = CachedToken(token=token_str, token_type="Bearer", expires_at=expires_at)
                _token_cache[credential.id] = cached
                return cached
            finally:
                if self._http_client is None:
                    await client.aclose()

    @staticmethod
    def _get_nested_value(data: dict[str, Any], path: str) -> Any:
        current: Any = data
        for key in path.split("."):
            if not isinstance(current, dict) or key not in current:
                return None
            current = current[key]
        return current

    async def invalidate_token(self, db: AsyncSession, credential_id: UUID) -> None:
        _token_cache.pop(credential_id, None)
        await CredentialRepository(db).expire_token(credential_id)

    async def apply_auth(
        self,
        db: AsyncSession,
        credential: ApiCredential | None,
        url: str,
        query: dict[str, Any],
        headers: dict[str, str],
        body: Any,
        force_refresh: bool = False,
    ) -> tuple[str, dict[str, Any], dict[str, str], Any]:
        new_query = dict(query)
        new_headers = dict(headers)
        new_body = copy.deepcopy(body)

        if credential is None or credential.auth_type == AuthType.none:
            return url, new_query, new_headers, new_body

        secrets = decrypt_json(credential.encrypted_secrets)
        spec = CredentialSpec.validate_credential_spec(credential.auth_type, credential.payload_structure)

        if credential.auth_type == AuthType.token_rotation:
            cached = await self.get_or_refresh_token(db, credential, force_refresh=force_refresh)
            assert spec.inject is not None
            val = _render_secrets(
                spec.inject.format,
                secrets,
                extra={"token": cached.token, "auth.token": cached.token},
            )
            _inject_value(spec.inject, val, new_query, new_headers, new_body)

        elif credential.auth_type in (AuthType.api_key, AuthType.bearer_token):
            assert spec.inject is not None
            extra = {"token": str(secrets.get("token", ""))} if "token" in secrets else None
            val = _render_secrets(spec.inject.format, secrets, extra=extra)
            _inject_value(spec.inject, val, new_query, new_headers, new_body)

        elif credential.auth_type == AuthType.basic_auth:
            assert spec.inject is not None
            if "basic_token" not in secrets and "username" in secrets:
                raw = f"{secrets['username']}:{secrets.get('password', '')}".encode("utf-8")
                secrets["basic_token"] = base64.b64encode(raw).decode("ascii")
            val = _render_secrets(spec.inject.format, secrets)
            _inject_value(spec.inject, val, new_query, new_headers, new_body)

        elif credential.auth_type == AuthType.custom_headers:
            if spec.inject is not None:
                val = _render_secrets(spec.inject.format, secrets)
                _inject_value(spec.inject, val, new_query, new_headers, new_body)
            elif isinstance(secrets.get("headers"), dict):
                for k, v in secrets["headers"].items():
                    new_headers[str(k)] = str(v)
            else:
                for k, v in secrets.items():
                    new_headers[str(k)] = str(v)

        elif credential.auth_type == AuthType.hmac_signature:
            secret_key = str(secrets.get("secret") or secrets.get("hmac_secret") or "")
            canonical = (
                json.dumps(new_body, separators=(",", ":"), sort_keys=True)
                if new_body is not None
                else ""
            )
            signature = hmac.new(secret_key.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256).hexdigest()
            if spec.inject is not None:
                val = _render_secrets(spec.inject.format, secrets, extra={"signature": signature})
                _inject_value(spec.inject, val, new_query, new_headers, new_body)
            else:
                new_headers["X-Signature"] = signature

        return url, new_query, new_headers, new_body
