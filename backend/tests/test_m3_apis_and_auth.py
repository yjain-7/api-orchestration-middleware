from __future__ import annotations

import json
from collections.abc import AsyncGenerator

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.database import Base, get_db
from app.core.vault import encrypt_json
from app.main import app
from app.models import ApiCredential, ApiCredentialToken, Organization
from app.models.enums import AuthType
from app.services.auth_manager import AuthManager, clear_memory_cache
from app.services.curl_parser import parse_curl_command


def test_curl_parser_bearer_and_nested_body() -> None:
    curl = """curl -X POST https://api.kyc-a.example/v2/{country}/verify?mode=sync&ref=abc123 \\
-H "Authorization: Bearer super_secret_jwt" \\
-H "Content-Type: application/json" \\
-d '{"id_number":"123456789012","holder":{"first":"Ravi","age":34},"consent":"Y"}'"""

    result = parse_curl_command(
        curl,
        constant_fields=["consent", "mode"],
        pii_fields=["id_number"],
    )

    assert result.detected_auth.auth_type == AuthType.bearer_token
    assert result.authentication == {"bearer": {"token": "super_secret_jwt"}}

    assert result.spec.request.headers["Authorization"] == "Bearer {{secret.access_token}}"
    assert result.spec.request.headers["Content-Type"] == "application/json"

    assert result.spec.source_curl_sanitized is not None
    assert "super_secret_jwt" not in result.spec.source_curl_sanitized
    assert "Bearer {{secret.access_token}}" in result.spec.source_curl_sanitized
    assert "?mode=sync&ref={{query.ref}}" in result.spec.source_curl_sanitized

    assert result.spec.request.url == "https://api.kyc-a.example/v2/{{path.country}}/verify"
    assert result.spec.request.query == {"mode": "sync", "ref": "{{query.ref}}"}
    assert result.spec.request.body == {
        "id_number": "{{body.id_number}}",
        "holder": {"first": "{{body.holder.first}}", "age": "{{body.holder.age}}"},
        "consent": "Y",
    }

    inputs = {inp.name: inp for inp in result.spec.inputs}
    assert inputs["country"].location == "path"
    assert inputs["ref"].location == "query"
    assert inputs["id_number"].location == "body"
    assert inputs["id_number"].pii is True
    assert inputs["holder.first"].location == "body"
    assert inputs["holder.age"].type == "integer"
    assert "consent" not in inputs
    assert "mode" not in inputs


def test_curl_parser_api_key_and_basic_auth() -> None:
    curl_key = 'curl -H "x-api-key: key_999" https://api.example.com/v1/check'
    res_key = parse_curl_command(curl_key)
    assert res_key.detected_auth.auth_type == AuthType.api_key
    assert res_key.authentication == {"api_key": {"name": "x-api-key", "value": "key_999"}}
    assert res_key.spec.request.headers["x-api-key"] == "{{secret.api_key}}"
    assert "key_999" not in (res_key.spec.source_curl_sanitized or "")
    assert "{{secret.api_key}}" in (res_key.spec.source_curl_sanitized or "")

    curl_basic = 'curl -u "myuser:mypass" https://api.example.com/v1/check'
    res_basic = parse_curl_command(curl_basic)
    assert res_basic.detected_auth.auth_type == AuthType.basic_auth
    assert res_basic.authentication == {"basic": {"username": "myuser", "password": "mypass"}}
    assert res_basic.spec.request.authentication == {
        "basic": {"username": "{{secret.basic_username}}", "password": "{{secret.basic_password}}"}
    }
    assert "Authorization" not in res_basic.spec.request.headers
    assert "mypass" not in (res_basic.spec.source_curl_sanitized or "")
    assert "--user '{{secret.basic_username}}:{{secret.basic_password}}'" in (
        res_basic.spec.source_curl_sanitized or ""
    )


def test_curl_parser_real_world_famous_apis() -> None:
    # 1. OpenAI Chat Completions API
    openai_curl = """curl https://api.openai.com/v1/chat/completions \\
  -H "Content-Type: application/json" \\
  -H "Authorization: Bearer sk-proj-liveSecretKey999" \\
  -d '{
    "model": "gpt-4o",
    "messages": [{"role": "user", "content": "Hello!"}],
    "temperature": 0.7
  }'"""
    res_openai = parse_curl_command(openai_curl, constant_fields=["model"])
    assert res_openai.authentication == {"bearer": {"token": "sk-proj-liveSecretKey999"}}
    assert res_openai.spec.request.headers["Authorization"] == "Bearer {{secret.access_token}}"
    assert res_openai.spec.request.method == "POST"
    assert res_openai.spec.request.body == {
        "model": "gpt-4o",
        "messages": [{"role": "{{body.messages[].role}}", "content": "{{body.messages[].content}}"}],
        "temperature": "{{body.temperature}}",
    }
    openai_inputs = {i.name: i for i in res_openai.spec.inputs}
    assert openai_inputs["temperature"].type == "number"
    assert openai_inputs["messages[].content"].example == "Hello!"

    # 2. Anthropic Messages API
    anthropic_curl = """curl https://api.anthropic.com/v1/messages \\
  -H "x-api-key: sk-ant-api03-secretKey" \\
  -H "anthropic-version: 2023-06-01" \\
  -H "content-type: application/json" \\
  -d '{"model": "claude-3-5-sonnet-20241022", "max_tokens": 1024, "messages": [{"role": "user", "content": "Hello, Claude!"}]}'"""
    res_anthropic = parse_curl_command(anthropic_curl)
    assert res_anthropic.authentication == {"api_key": {"name": "x-api-key", "value": "sk-ant-api03-secretKey"}}
    assert res_anthropic.spec.request.headers["x-api-key"] == "{{secret.api_key}}"
    assert res_anthropic.spec.request.headers["anthropic-version"] == "2023-06-01"
    assert res_anthropic.spec.request.body == {
        "model": "{{body.model}}",
        "max_tokens": "{{body.max_tokens}}",
        "messages": [{"role": "{{body.messages[].role}}", "content": "{{body.messages[].content}}"}],
    }

    # 3. Razorpay Orders API
    razorpay_curl = """curl -X POST https://api.razorpay.com/v1/orders \\
-u "rzp_test_1DP5mmOlF5G5ag:thisIsMyRazorpaySecret" \\
-H "Content-Type: application/json" \\
-d '{"amount": 50000, "currency": "INR", "receipt": "receipt_id_11", "notes": {"key1": "value3", "key2": "value2"}}'"""
    res_rzp = parse_curl_command(razorpay_curl, constant_fields=["currency"])
    assert res_rzp.authentication == {
        "basic": {"username": "rzp_test_1DP5mmOlF5G5ag", "password": "thisIsMyRazorpaySecret"}
    }
    assert res_rzp.spec.request.body == {
        "amount": "{{body.amount}}",
        "currency": "INR",
        "receipt": "{{body.receipt}}",
        "notes": {"key1": "{{body.notes.key1}}", "key2": "{{body.notes.key2}}"},
    }

    # 4. Twilio SendGrid v3 Mail Send API
    sendgrid_curl = """curl --request POST \\
  --url https://api.sendgrid.com/v3/mail/send \\
  --header 'Authorization: Bearer SG.sendgridSecretToken123' \\
  --header 'Content-Type: application/json' \\
  --data '{
    "personalizations": [{"to": [{"email": "recipient@example.com", "name": "Recipient Name"}], "subject": "Hello!"}],
    "from": {"email": "sender@yourdomain.com", "name": "Your Name"},
    "content": [{"type": "text/plain", "value": "Test email"}]
  }'"""
    res_sg = parse_curl_command(sendgrid_curl)
    assert res_sg.spec.request.body == {
        "personalizations": [
            {
                "to": [
                    {
                        "email": "{{body.personalizations[].to[].email}}",
                        "name": "{{body.personalizations[].to[].name}}",
                    }
                ],
                "subject": "{{body.personalizations[].subject}}",
            }
        ],
        "from": {"email": "{{body.from.email}}", "name": "{{body.from.name}}"},
        "content": [
            {"type": "{{body.content[].type}}", "value": "{{body.content[].value}}"}
        ],
    }

    # 5. Cashfree Verification KYC Bank Account Sync API
    cashfree_curl = """curl --request POST \\
  --url https://sandbox.cashfree.com/verification/bank-account/sync \\
  --header 'Content-Type: application/json' \\
  --header 'x-client-id: CF_CLIENT_ID_999' \\
  --header 'x-client-secret: CF_SECRET_999' \\
  --data '{"bank_account": "26291800001191", "ifsc": "YESB0000001", "name": "John Doe", "phone": "9999999999"}'"""
    res_cf = parse_curl_command(cashfree_curl, pii_fields=["bank_account", "phone"])
    assert res_cf.authentication == {
        "custom_headers": {"x-client-id": "CF_CLIENT_ID_999", "x-client-secret": "CF_SECRET_999"}
    }
    assert res_cf.spec.request.headers["x-client-id"] == "{{secret.x_client_id}}"
    assert res_cf.spec.request.headers["x-client-secret"] == "{{secret.x_client_secret}}"
    assert "CF_SECRET_999" not in (res_cf.spec.source_curl_sanitized or "")

    # 6. HubSpot CRM v3 Contacts Search API
    hubspot_curl = """curl --location --request POST \\
  --url=https://api.hubapi.com/crm/v3/objects/contacts/search \\
  --header 'Authorization: Bearer pat-na1-hubspotSecretToken' \\
  --header 'Content-Type: application/json' \\
  --data '{"filterGroups": [{"filters": [{"propertyName": "email", "operator": "EQ", "value": "example@hubspot.com"}]}], "properties": ["firstname", "lastname", "email"], "limit": 10}'"""
    res_hs = parse_curl_command(hubspot_curl)
    assert res_hs.spec.request.body == {
        "filterGroups": [
            {
                "filters": [
                    {
                        "propertyName": "{{body.filterGroups[].filters[].propertyName}}",
                        "operator": "{{body.filterGroups[].filters[].operator}}",
                        "value": "{{body.filterGroups[].filters[].value}}",
                    }
                ]
            }
        ],
        "properties": "{{body.properties}}",
        "limit": "{{body.limit}}",
    }

    # 7. Twilio SMS API (--data-urlencode multi-flag + Basic auth -u)
    twilio_curl = """curl -X POST \\
  "https://api.twilio.com/2010-04-01/Accounts/ACXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX/Messages.json" \\
  --data-urlencode "From=+14155552671" \\
  --data-urlencode "To=+919876543210" \\
  --data-urlencode "Body=Your OTP is 482913" \\
  -u "ACXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX:YOUR_AUTH_TOKEN" """
    res_twilio = parse_curl_command(twilio_curl, constant_fields=["From"], pii_fields=["To"])
    assert res_twilio.detected_request_format == "form_urlencoded"
    assert res_twilio.spec.request.content_type == "application/x-www-form-urlencoded"
    assert res_twilio.authentication == {
        "basic": {"username": "ACXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX", "password": "YOUR_AUTH_TOKEN"}
    }
    assert res_twilio.spec.request.body == {
        "From": "+14155552671",
        "To": "{{body.To}}",
        "Body": "{{body.Body}}",
    }


def test_curl_parser_full_stress_and_22_regression_cases() -> None:
    # Full stress-test cURL with multi-auth (API-Key + Bearer + --user), cookies, query, path param, nested JSON & arrays
    stress_curl = r"""curl --request POST \
  --url "https://api.example.com/v1/customers/cust_123/orders?source=web&utm_campaign=summer&include=payment,shipping" \
  --header "Content-Type: application/json" \
  --header "Accept: application/json" \
  --header "X-API-Key: test_api_key_123" \
  --header "X-Request-ID: req_987654" \
  --header "X-Customer-ID: cust_123" \
  --header "X-Customer-Type: premium" \
  --header "X-Environment: sandbox" \
  --header "Authorization: Bearer test_access_token" \
  --cookie "session_id=session_abc123; device_id=device_xyz789" \
  --user "test_user:test_password" \
  --data-raw '{
    "order": {
      "order_id": "ord_12345",
      "amount": 4999.00,
      "currency": "INR",
      "description": "Premium subscription"
    },
    "customer": {
      "id": "cust_123",
      "name": "John Doe",
      "email": "john@example.com",
      "phone": "+919876543210"
    },
    "payment": {
      "method": "card",
      "card": {
        "last4": "4242",
        "network": "visa"
      }
    },
    "items": [
      {
        "id": "item_001",
        "name": "Premium Plan",
        "quantity": 1,
        "price": 4999.00
      }
    ],
    "metadata": {
      "source": "website",
      "campaign": "summer_2026",
      "ip_address": "192.168.1.10"
    }
  }'"""

    res = parse_curl_command(
        stress_curl,
        constant_fields=["order.currency"],
        pii_fields=["customer.email", "customer.phone"],
        detect_path_params=True,
    )
    req = res.spec.request

    # 1. Method, path param, query params, content-type
    assert req.method == "POST"
    assert req.url == "https://api.example.com/v1/customers/{{path.customer_id}}/orders"
    assert req.query == {
        "source": "{{query.source}}",
        "utm_campaign": "{{query.utm_campaign}}",
        "include": "{{query.include}}",
    }
    assert req.content_type == "application/json"

    # 2. ALL headers preserved & secrets sanitized (no duplicate Authorization header)
    assert req.headers == {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "X-API-Key": "{{secret.api_key}}",
        "X-Request-ID": "req_987654",
        "X-Customer-ID": "cust_123",
        "X-Customer-Type": "premium",
        "X-Environment": "sandbox",
        "Authorization": "Bearer {{secret.access_token}}",
    }

    # 3. Cookies preserved separately & in inputs
    assert req.cookies == {
        "session_id": "{{cookie.session_id}}",
        "device_id": "{{cookie.device_id}}",
    }

    # 4. Multi-auth preserved without overwriting
    assert req.authentication == {
        "basic": {"username": "{{secret.basic_username}}", "password": "{{secret.basic_password}}"}
    }
    assert res.authentication == {
        "api_key": {"name": "X-API-Key", "value": "test_api_key_123"},
        "bearer": {"token": "test_access_token"},
        "basic": {"username": "test_user", "password": "test_password"},
    }

    # 5. Canonical body paths, arrays, and nested constant
    assert req.body["order"]["currency"] == "INR"
    assert req.body["order"]["amount"] == "{{body.order.amount}}"
    assert req.body["customer"]["id"] == "{{body.customer.id}}"
    assert req.body["payment"]["card"]["last4"] == "{{body.payment.card.last4}}"
    assert req.body["items"] == [
        {
            "id": "{{body.items[].id}}",
            "name": "{{body.items[].name}}",
            "quantity": "{{body.items[].quantity}}",
            "price": "{{body.items[].price}}",
        }
    ]

    # 6. Inputs preserve exact locations & types
    inputs_by_key = {(i.location, i.name): i for i in res.spec.inputs}
    assert inputs_by_key[("path", "customer_id")].example == "cust_123"
    assert inputs_by_key[("cookie", "session_id")].example == "session_abc123"
    assert inputs_by_key[("body", "order.amount")].type == "number"
    assert inputs_by_key[("body", "items[].quantity")].type == "integer"
    assert inputs_by_key[("body", "items[].price")].type == "number"
    assert inputs_by_key[("body", "customer.email")].pii is True
    assert ("body", "order.currency") not in inputs_by_key

    # 7. source_curl_sanitized preserves query, headers, cookies, --user, and leaks zero secrets
    san = res.spec.source_curl_sanitized or ""
    assert "?source={{query.source}}&utm_campaign={{query.utm_campaign}}&include={{query.include}}" in san
    assert "--cookie 'session_id={{cookie.session_id}}; device_id={{cookie.device_id}}'" in san
    assert "--user '{{secret.basic_username}}:{{secret.basic_password}}'" in san
    assert san.count("Authorization:") == 1
    for secret in ("test_api_key_123", "test_access_token", "test_password", "session_abc123"):
        assert secret not in san

    # Additional regression checks: GET + query, bool/null/escaped JSON, --form multipart, duplicate headers
    res_get = parse_curl_command("curl 'https://api.example.com/v1/items?page=2&limit=50'")
    assert res_get.spec.request.method == "GET"
    assert res_get.spec.request.query == {"page": "{{query.page}}", "limit": "{{query.limit}}"}

    res_types = parse_curl_command(
        """curl -X POST https://api.example.com/v1/types -d '{"active":true,"deleted_at":null,"note":"line1\\n\\"quoted\\""}'"""
    )
    type_inputs = {i.name: i for i in res_types.spec.inputs}
    assert type_inputs["active"].type == "boolean"
    assert type_inputs["deleted_at"].type == "null"
    assert type_inputs["note"].example == 'line1\n"quoted"'

    res_form = parse_curl_command(
        """curl -X POST https://api.example.com/v1/upload -F "purpose=kyc" -F "file=@/tmp/id.png" """
    )
    assert res_form.detected_request_format == "multipart"
    assert res_form.spec.request.content_type == "multipart/form-data"
    assert res_form.spec.request.body == {"purpose": "{{body.purpose}}", "file": "{{body.file}}"}

    res_dup_hdr = parse_curl_command(
        """curl https://api.example.com/v1/multi -H "X-Tag: alpha" -H "X-Tag: beta" """
    )
    assert res_dup_hdr.spec.request.headers["X-Tag"] == ["alpha", "beta"]


@pytest.mark.asyncio
async def test_auth_manager_static_and_token_rotation() -> None:
    clear_memory_cache()
    test_engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    TestSessionLocal = async_sessionmaker(bind=test_engine, class_=AsyncSession, expire_on_commit=False)

    try:
        async with TestSessionLocal() as db:
            org = Organization(
                name="Auth Test Org",
                slug="auth-test-org",
                org_api_key_prefix="orch_live_test1",
                org_api_key_hash="hash",
                settings={},
            )
            db.add(org)
            await db.commit()
            await db.refresh(org)

            cred_api_key = ApiCredential(
                org_id=org.id,
                name="test_api_key",
                auth_type=AuthType.api_key,
                payload_structure={
                    "inject": {"in": "header", "name": "X-API-Key", "format": "{{secret.api_key}}"}
                },
                encrypted_secrets=encrypt_json({"api_key": "test_key_123"})[0],
            )
            db.add(cred_api_key)

            cred_basic = ApiCredential(
                org_id=org.id,
                name="test_basic",
                auth_type=AuthType.basic_auth,
                payload_structure={
                    "inject": {"in": "header", "name": "Authorization", "format": "Basic {{secret.basic_token}}"}
                },
                encrypted_secrets=encrypt_json({"username": "user", "password": "pass"})[0],
            )
            db.add(cred_basic)

            cred_hmac = ApiCredential(
                org_id=org.id,
                name="test_hmac",
                auth_type=AuthType.hmac_signature,
                payload_structure={
                    "inject": {"in": "header", "name": "X-Signature", "format": "sha256={{signature}}"}
                },
                encrypted_secrets=encrypt_json({"secret": "hmac_key_secret"})[0],
            )
            db.add(cred_hmac)
            await db.commit()

            auth_mgr = AuthManager()
            _, _, headers_key, _ = await auth_mgr.apply_auth(
                db, cred_api_key, "https://api.example.com", {}, {}, None
            )
            assert headers_key["X-API-Key"] == "test_key_123"

            _, _, headers_basic, _ = await auth_mgr.apply_auth(
                db, cred_basic, "https://api.example.com", {}, {}, None
            )
            assert headers_basic["Authorization"] == "Basic dXNlcjpwYXNz"

            _, _, headers_hmac, _ = await auth_mgr.apply_auth(
                db, cred_hmac, "https://api.example.com", {}, {}, {"amount": 500}
            )
            assert headers_hmac["X-Signature"].startswith("sha256=")
            assert len(headers_hmac["X-Signature"]) == len("sha256=") + 64

            call_count = 0

            def handle_token_request(request: httpx.Request) -> httpx.Response:
                nonlocal call_count
                call_count += 1
                body_data = json.loads(request.content.decode("utf-8"))
                assert body_data["client_id"] == "cid"
                assert body_data["client_secret"] == "csec"
                return httpx.Response(
                    200,
                    json={"data": {"access_token": f"tok_{call_count}", "expires_in": 3600}},
                )

            mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handle_token_request))
            try:
                cred_rot = ApiCredential(
                    org_id=org.id,
                    name="test_token_rotation",
                    auth_type=AuthType.token_rotation,
                    payload_structure={
                        "token_request": {
                            "method": "POST",
                            "url": "https://auth.provider.test/oauth/token",
                            "headers": {"Content-Type": "application/json"},
                            "body": {
                                "grant_type": "client_credentials",
                                "client_id": "{{secret.client_id}}",
                                "client_secret": "{{secret.client_secret}}",
                            },
                        },
                        "extract": {"token": "data.access_token", "expires_in": "data.expires_in"},
                        "inject": {"in": "header", "name": "Authorization", "format": "Bearer {{token}}"},
                    },
                    encrypted_secrets=encrypt_json({"client_id": "cid", "client_secret": "csec"})[0],
                )
                db.add(cred_rot)
                await db.commit()
                await db.refresh(cred_rot)

                rot_mgr = AuthManager(http_client=mock_client)

                _, _, h1, _ = await rot_mgr.apply_auth(
                    db, cred_rot, "https://api.example.com", {}, {}, None
                )
                assert h1["Authorization"] == "Bearer tok_1"
                assert call_count == 1

                _, _, h2, _ = await rot_mgr.apply_auth(
                    db, cred_rot, "https://api.example.com", {}, {}, None
                )
                assert h2["Authorization"] == "Bearer tok_1"
                assert call_count == 1

                clear_memory_cache()
                _, _, h3, _ = await rot_mgr.apply_auth(
                    db, cred_rot, "https://api.example.com", {}, {}, None
                )
                assert h3["Authorization"] == "Bearer tok_1"
                assert call_count == 1

                await rot_mgr.invalidate_token(db, cred_rot.id)
                _, _, h4, _ = await rot_mgr.apply_auth(
                    db, cred_rot, "https://api.example.com", {}, {}, None
                )
                assert h4["Authorization"] == "Bearer tok_2"
                assert call_count == 2

                token_row = (
                    await db.execute(
                        select(ApiCredentialToken).where(ApiCredentialToken.credential_id == cred_rot.id)
                    )
                ).scalar_one()
                assert token_row.refresh_count == 2
            finally:
                await mock_client.aclose()
    finally:
        clear_memory_cache()
        await test_engine.dispose()


@pytest.mark.asyncio
async def test_admin_credentials_and_apis_crud_lifecycle() -> None:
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
                    "org_name": "Test Org",
                    "email": "dev@test.example",
                    "name": "Dev User",
                    "password": "securepassword123",
                },
            )
            assert reg_res.status_code == 201
            access_token = reg_res.json()["access_token"]
            auth_headers = {"Authorization": f"Bearer {access_token}"}

            cred_res = await client.post(
                "/admin/v1/credentials",
                json={
                    "name": "Provider B API Key",
                    "auth_type": "api_key",
                    "payload_structure": {
                        "inject": {"in": "header", "name": "X-API-Key", "format": "{{secret.api_key}}"}
                    },
                    "secrets": {"api_key": "live_secret_value_999"},
                },
                headers=auth_headers,
            )
            assert cred_res.status_code == 201, cred_res.text
            cred_data = cred_res.json()
            assert cred_data["secret_keys"] == ["api_key"]
            assert "live_secret_value_999" not in cred_res.text
            cred_id = cred_data["id"]

            list_cred_res = await client.get("/admin/v1/credentials", headers=auth_headers)
            assert list_cred_res.status_code == 200
            assert len(list_cred_res.json()) == 1

            test_res = await client.post(
                f"/admin/v1/credentials/{cred_id}/test-token",
                headers=auth_headers,
            )
            assert test_res.status_code == 200
            assert test_res.json()["status"] == "ok"

            curl = """curl -X POST https://api.kyc-a.example/v2/{country}/verify?mode=sync&ref=abc123 \\
-H "Authorization: Bearer super_secret_jwt" \\
-H "Content-Type: application/json" \\
-d '{"id_number":"123456789012","holder":{"first":"Ravi","age":34},"consent":"Y"}'"""

            parse_res = await client.post(
                "/admin/v1/apis/parse-curl",
                json={
                    "curl_command": curl,
                    "constant_fields": ["consent", "mode"],
                    "pii_fields": ["id_number"],
                },
                headers=auth_headers,
            )
            assert parse_res.status_code == 200, parse_res.text
            spec = parse_res.json()["spec"]

            api_res = await client.post(
                "/admin/v1/apis",
                json={
                    "name": "KYC A - Aadhaar Verify",
                    "category": "kyc",
                    "credential_id": cred_id,
                    "cost_per_call": "2.500000",
                    "payload_structure": spec,
                },
                headers=auth_headers,
            )
            assert api_res.status_code == 201, api_res.text
            api_data = api_res.json()
            assert api_data["slug"] == "kyc-a-aadhaar-verify"
            assert api_data["spec_version"] == 1
            api_id = api_data["id"]

            patch_cost = await client.patch(
                f"/admin/v1/apis/{api_id}",
                json={"cost_per_call": "3.000000"},
                headers=auth_headers,
            )
            assert patch_cost.status_code == 200
            assert patch_cost.json()["spec_version"] == 1

            patch_spec = await client.patch(
                f"/admin/v1/apis/{api_id}",
                json={"payload_structure": {**spec, "timeout_ms": 8000}},
                headers=auth_headers,
            )
            assert patch_spec.status_code == 200
            assert patch_spec.json()["spec_version"] == 2
            assert patch_spec.json()["payload_structure"]["timeout_ms"] == 8000

            del_api = await client.delete(f"/admin/v1/apis/{api_id}", headers=auth_headers)
            assert del_api.status_code == 204

            list_apis = await client.get("/admin/v1/apis", headers=auth_headers)
            assert list_apis.status_code == 200
            assert list_apis.json() == []

            del_cred = await client.delete(f"/admin/v1/credentials/{cred_id}", headers=auth_headers)
            assert del_cred.status_code == 204

            list_creds_after = await client.get("/admin/v1/credentials", headers=auth_headers)
            assert list_creds_after.status_code == 200
            assert list_creds_after.json() == []
    finally:
        app.dependency_overrides.clear()
        await test_engine.dispose()
