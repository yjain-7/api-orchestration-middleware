from __future__ import annotations

from collections.abc import AsyncGenerator
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.database import Base, get_db
from app.core.vault import decrypt_json, encrypt_json
from app.main import app
from app.models.enums import (
    AttemptOutcome,
    AuthType,
    CostUnit,
    POSTGRES_ENUM_MAP,
    UserRole,
)
from app.schemas.payload_structure import (
    ApiGroupItemSpec,
    ApiGroupSpec,
    ApiSpec,
    CredentialSpec,
)


def test_enums_parity() -> None:
    assert len(POSTGRES_ENUM_MAP) == 13
    assert UserRole.owner.value == "owner"
    assert AttemptOutcome.rate_limited.value == "rate_limited"
    assert CostUnit.per_call.value == "per_call"
    assert len(Base.metadata.tables) == 9


def test_vault_roundtrip_and_tamper() -> None:
    data = {"client_id": "id1", "client_secret": "s3cr3t"}
    blob, key_id = encrypt_json(data)
    assert key_id == "k1"
    decrypted = decrypt_json(blob)
    assert decrypted == data

    tampered = bytearray(blob)
    tampered[-1] ^= 0xFF
    with pytest.raises(Exception):
        decrypt_json(bytes(tampered))


def test_pydantic_specs_validation() -> None:
    spec_dict = {
        "inject": {"in": "header", "name": "Authorization", "format": "Bearer {{token}}"},
        "token_request": {
            "method": "POST",
            "url": "https://auth.kyc-a.example/oauth/token",
            "headers": {"Content-Type": "application/json"},
            "body": {"grant_type": "client_credentials"},
        },
        "extract": {"token": "access_token", "expires_in": "expires_in"},
    }
    cred_spec = CredentialSpec.validate_credential_spec(AuthType.token_rotation, spec_dict)
    assert cred_spec.inject is not None
    assert cred_spec.inject.in_ == "header"

    with pytest.raises(ValueError):
        CredentialSpec.validate_credential_spec(
            AuthType.token_rotation,
            {"inject": {"in": "header", "name": "Authorization", "format": "Bearer {{token}}"}},
        )

    api_spec = ApiSpec.model_validate(
        {
            "spec_schema": 1,
            "request": {"method": "POST", "url": "https://api.kyc-a.example/v2/aadhaar/verify"},
            "inputs": [{"name": "id_number", "location": "body", "type": "string", "required": True, "pii": True}],
            "timeout_ms": 3000,
        }
    )
    assert api_spec.timeout_ms == 3000

    with pytest.raises(Exception):
        ApiSpec.model_validate(
            {
                "spec_schema": 1,
                "request": {"method": "GET", "url": "https://api.example.com"},
                "timeout_ms": 90000,
            }
        )

    group_spec = ApiGroupSpec.model_validate(
        {
            "spec_schema": 1,
            "request": {"sample": {"aadhaar": "1234"}, "schema": {"type": "object"}},
            "response": {"sample": {"verified": True}, "schema": {"type": "object"}},
        }
    )
    assert group_spec.spec_schema == 1

    item_spec = ApiGroupItemSpec.model_validate(
        {
            "spec_schema": 1,
            "request_transform": {"engine": "jsonata", "expr": "$"},
            "response_transform": {"engine": "jsonata", "success": "$"},
        }
    )
    assert item_spec.retry.count == 0


@pytest.mark.asyncio
async def test_org_auth_and_api_key_lifecycle() -> None:
    test_engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    TestSessionLocal = async_sessionmaker(bind=test_engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        async with TestSessionLocal() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            reg_res = await client.post(
                "/admin/v1/auth/register",
                json={
                    "org_name": "Acme Fintech",
                    "email": "dev@acme.example",
                    "name": "Dev User",
                    "password": "securepassword123",
                },
            )
            assert reg_res.status_code == 201, reg_res.text
            reg_data = reg_res.json()
            access_token = reg_data["access_token"]
            org_api_key = reg_data["org_api_key"]
            assert org_api_key.startswith("orch_live_")
            assert reg_data["org"]["slug"] == "acme-fintech"

            bad_login = await client.post(
                "/admin/v1/auth/login",
                json={"email": "dev@acme.example", "password": "wrongpassword"},
            )
            assert bad_login.status_code == 401

            good_login = await client.post(
                "/admin/v1/auth/login",
                json={"email": "dev@acme.example", "password": "securepassword123"},
            )
            assert good_login.status_code == 200

            org_res = await client.get(
                "/admin/v1/org",
                headers={"Authorization": f"Bearer {access_token}"},
            )
            assert org_res.status_code == 200
            assert org_res.json()["slug"] == "acme-fintech"

            add_member = await client.post(
                "/admin/v1/org/users",
                json={
                    "email": "member@acme.example",
                    "name": "Member User",
                    "password": "memberpassword123",
                    "role": "member",
                },
                headers={"Authorization": f"Bearer {access_token}"},
            )
            assert add_member.status_code == 201

            member_login = await client.post(
                "/admin/v1/auth/login",
                json={"email": "member@acme.example", "password": "memberpassword123"},
            )
            assert member_login.status_code == 200
            member_token = member_login.json()["access_token"]

            member_org_res = await client.get(
                "/admin/v1/org",
                headers={"Authorization": f"Bearer {member_token}"},
            )
            assert member_org_res.status_code == 200

            member_rotate = await client.post(
                "/admin/v1/org/api-key/rotate",
                headers={"Authorization": f"Bearer {member_token}"},
            )
            assert member_rotate.status_code == 403

            verify_res = await client.get(
                "/v1/org/verify",
                headers={"X-API-Key": org_api_key},
            )
            assert verify_res.status_code == 200
            assert verify_res.json()["slug"] == "acme-fintech"

            rotate_res = await client.post(
                "/admin/v1/org/api-key/rotate",
                headers={"Authorization": f"Bearer {access_token}"},
            )
            assert rotate_res.status_code == 200
            new_org_api_key = rotate_res.json()["org_api_key"]
            assert new_org_api_key != org_api_key

            old_verify = await client.get(
                "/v1/org/verify",
                headers={"X-API-Key": org_api_key},
            )
            assert old_verify.status_code == 401

            new_verify = await client.get(
                "/v1/org/verify",
                headers={"X-API-Key": new_org_api_key},
            )
            assert new_verify.status_code == 200
    finally:
        app.dependency_overrides.clear()
        await test_engine.dispose()
