# Data Model — Phase 1 (M1)

Status: **draft for approval**. Stack: PostgreSQL 16 + Python (FastAPI, SQLAlchemy 2.0). Designed so the future Go data plane reads the same tables and specs.

---

## 1. Design rules

1. **Hybrid layout.** Real columns for identity, links, lifecycle and anything filtered or aggregated. One versioned `spec` JSONB for behavior (request template, inputs, transformers).
2. **Enums in the database.** Every discriminator (`kind`, `auth_type`, `*_format`, `status`, `outcome` …) is a native Postgres enum column. The column picks the typed model (Pydantic now, Go struct later) that validates `spec`. The type is never duplicated inside `spec`.
3. **Secrets never in a spec.** Only `api_credentials.encrypted_secrets` holds them (AES-GCM). Specs refer to credentials by ID, so specs can be shown, exported and synced safely.
4. **Data with its own rate of change gets its own table.** Rotated tokens → `api_credential_tokens`. Traffic → log tables. Specs change only on human edits.
5. **Every executable spec is versioned.** `spec_version` increments on each edit and is copied into logs, so any log row can be traced to the exact config that produced it.
6. **Format-agnostic core.** Transformers always produce and consume JSON-shaped data. A codec per `data_format` encodes the outbound request and decodes the provider response. New formats = new enum value + new codec (see §6).
7. **Soft delete** (`deleted_at`) for config tables, so logs keep valid foreign keys.

---

## 2. Relationship model

```mermaid
erDiagram
    organizations ||--o{ users : "has members"
    organizations ||--o{ api_credentials : owns
    organizations ||--o{ apis : owns
    organizations ||--o{ api_groups : owns
    api_credentials ||--o| api_credential_tokens : "caches token"
    api_credentials |o--o{ apis : "authenticates"
    api_groups ||--o{ api_group_items : contains
    apis ||--o{ api_group_items : "reused in"
    api_groups ||--o{ group_execution_logs : "logged as"
    group_execution_logs ||--o{ api_execution_logs : "attempts"
    apis ||--o{ api_execution_logs : "called in"
    apis |o--o{ group_execution_logs : "winning api"

    organizations {
        UUID id PK
        TEXT name
        TEXT slug UK
        TEXT org_api_key_prefix
        TEXT org_api_key_hash
        JSONB settings
    }
    users {
        UUID id PK
        UUID org_id FK
        TEXT email UK
        TEXT password_hash
        user_role role
        user_status status
    }
    api_credentials {
        UUID id PK
        UUID org_id FK
        TEXT name
        auth_type auth_type
        JSONB payload_structure "non-secret"
        BYTEA encrypted_secrets
        TEXT encryption_key_id
    }
    api_credential_tokens {
        UUID credential_id PK
        UUID org_id FK
        BYTEA encrypted_token
        TIMESTAMPTZ fetched_at
        TIMESTAMPTZ expires_at
        INT refresh_count
    }
    apis {
        UUID id PK
        UUID org_id FK
        TEXT slug
        api_kind kind
        api_category category
        config_status status
        data_format request_format
        data_format response_format
        UUID credential_id FK
        NUMERIC cost_per_call
        cost_unit cost_unit
        JSONB payload_structure
        INT spec_version
    }
    api_groups {
        UUID id PK
        UUID org_id FK
        TEXT slug
        interaction_mode interaction_mode
        routing_strategy routing_strategy
        config_status status
        JSONB payload_structure
        INT spec_version
    }
    api_group_items {
        UUID id PK
        UUID group_id FK
        UUID api_id FK
        INT priority
        BOOL enabled
        JSONB payload_structure "transformers"
        INT spec_version
        JSONB prompt_history
    }
    group_execution_logs {
        UUID id PK "trace_id"
        UUID org_id FK
        UUID group_id FK
        request_source source
        execution_status status
        UUID winning_api_id FK
        INT total_response_time_ms
        NUMERIC total_cost
    }
    api_execution_logs {
        UUID id PK
        UUID group_execution_id FK
        UUID group_id FK
        UUID api_id FK
        INT attempt_number
        attempt_outcome outcome
        INT response_time_ms
        NUMERIC cost
    }
```

Key points:
- One `api` → many groups via `api_group_items`. The transformer lives on the **item**, because it is specific to a (group, api) pair.
- One `api_credential` → many `apis` → **one shared rotating token**.
- Logs reference `group_id` and `api_id` directly, so the three analytics levels need no extra joins.

---

## 3. Enums (Postgres native, mirrored by Python `StrEnum`)

| Enum | Phase 1 values | Planned additions |
|---|---|---|
| `user_role` | `owner`, `admin`, `member` | `viewer` |
| `user_status` | `active`, `invited`, `disabled` | |
| `api_kind` | `http_api` | `graphql_api`, `soap_api`, `grpc_api` |
| `api_category` | `otp`, `kyc`, `payment`, `llm`, `custom` | `email`, `banking`, `fraud` |
| `data_format` | `json` | `form_urlencoded`, `multipart`, `xml`, `text` |
| `auth_type` | `none`, `api_key`, `bearer_token`, `basic_auth`, `token_rotation`, `hmac_signature`, `custom_headers` | `mtls`, `aws_sigv4`, `oauth2_auth_code` |
| `config_status` | `draft`, `active`, `disabled` | |
| `interaction_mode` | `stateless`, `side_effect`, `async_webhook` | |
| `routing_strategy` | `priority_failover`, `weighted`, `lowest_cost`, `lowest_latency` | `ai_scored` |
| `execution_status` | `succeeded`, `failed`, `processing_async` | |
| `attempt_outcome` | `succeeded`, `timeout`, `http_4xx`, `http_5xx`, `rate_limited`, `auth_error`, `transform_error`, `circuit_open`, `network_error` | |
| `request_source` | `api`, `mcp`, `playground` | |
| `cost_unit` | `per_call`, `per_1k_tokens`, `percentage_bps` | |

Rules: values are **add-only** (`ALTER TYPE … ADD VALUE`). Removal = deprecate in code. A CI test compares each Python enum with `pg_enum` and fails on drift.

---

## 4. Tables

Common columns on config tables (`api_credentials`, `apis`, `api_groups`, `api_group_items`): `created_by`, `updated_by` (FK `users`), `created_at`, `updated_at`, `deleted_at` (not on items, which hard-delete with their group).

### 4.1 `organizations`
| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | |
| `name` | TEXT | |
| `slug` | TEXT UNIQUE | |
| `org_api_key_prefix` | TEXT | Public prefix used to look up the key |
| `org_api_key_hash` | TEXT | SHA-256 of the full key; plain key shown once |
| `settings` | JSONB | currency, default timeout, AI mapper config |

> [!NOTE]
> Open question: one key per org (as here) vs. an `org_api_keys` table for rotation and test/live keys.

### 4.2 `users`
| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | |
| `org_id` | UUID FK → organizations | CASCADE |
| `email` | TEXT UNIQUE | |
| `name` | TEXT | |
| `password_hash` | TEXT | argon2id |
| `role` | `user_role` | |
| `status` | `user_status` | |
| `last_login_at` | TIMESTAMPTZ | |

> [!NOTE]
> Open question: one org per user (as here) vs. an `org_members` join table.

### 4.3 `api_credentials`
| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | |
| `org_id` | UUID FK | |
| `name` | TEXT | e.g. "Provider A prod" |
| `auth_type` | `auth_type` | Picks the spec model and handler |
| `payload_structure` | JSONB | **Non-secret** settings (token URL, extract paths, inject rules) |
| `encrypted_secrets` | BYTEA | AES-GCM JSON of secrets only |
| `encryption_key_id` | TEXT | Allows master-key rotation |

### 4.4 `api_credential_tokens`
| Column | Type | Notes |
|---|---|---|
| `credential_id` | UUID PK, FK → api_credentials | CASCADE, 1:1 |
| `org_id` | UUID FK | |
| `encrypted_token` | BYTEA | Access token (+ refresh token if returned) |
| `token_type` | TEXT | e.g. `Bearer` |
| `fetched_at`, `expires_at` | TIMESTAMPTZ | `expires_at` from response, else `default_ttl_sec` |
| `refresh_count` | INT | |
| `last_error` | TEXT NULL | Last failed refresh |

Reuse flow: memory → this row → refresh under `pg_advisory_xact_lock(credential_id)` → upsert. On provider 401: refresh once, retry once.

### 4.5 `apis`
| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | |
| `org_id` | UUID FK | |
| `name` | TEXT | |
| `slug` | TEXT | UNIQUE (`org_id`, `slug`) |
| `kind` | `api_kind` | Picks the spec model and executor |
| `category` | `api_category` | |
| `status` | `config_status` | |
| `request_format`, `response_format` | `data_format` | Phase 1: `json` only (enforced by the enum) |
| `credential_id` | UUID FK NULL → api_credentials | NULL = no auth |
| `cost_per_call` | NUMERIC(12,6) | |
| `cost_unit` | `cost_unit` | |
| `billable_outcomes` | `attempt_outcome[]` | Default `{succeeded}` |
| `payload_structure` | JSONB | Request template, inputs, response contract, timeout (§5.3) |
| `spec_version` | INT | +1 on every edit |

### 4.6 `api_groups`
| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | |
| `org_id` | UUID FK | |
| `name`, `description` | TEXT | |
| `slug` | TEXT | UNIQUE (`org_id`, `slug`); exposed as `POST /v1/groups/{slug}` |
| `interaction_mode` | `interaction_mode` | |
| `routing_strategy` | `routing_strategy` | |
| `fallback_on` | `attempt_outcome[]` | Outcomes that trigger the next API |
| `status` | `config_status` | |
| `payload_structure` | JSONB | Client request/response samples + JSON Schemas |
| `spec_version` | INT | |

### 4.7 `api_group_items`
| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | |
| `group_id` | UUID FK → api_groups | CASCADE |
| `api_id` | UUID FK → apis | RESTRICT |
| `priority` | INT | 1 = primary |
| `enabled` | BOOL | |
| `weight` | INT | For `weighted` routing |
| `payload_structure` | JSONB | Request/response transformers, overrides |
| `spec_version` | INT | Copied to `api_execution_logs` |
| `prompt_history` | JSONB | Edit trail; not synced to the data plane |

UNIQUE (`group_id`, `api_id`).

### 4.8 `group_execution_logs` (one row per client call)
| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | trace_id, returned to the client |
| `org_id`, `group_id` | UUID FK | |
| `group_spec_version` | INT | |
| `source` | `request_source` | Keeps playground/MCP separate in analytics |
| `idempotency_key` | TEXT NULL | Partial UNIQUE (`org_id`, `group_id`, `idempotency_key`) |
| `status` | `execution_status` | |
| `winning_api_id` | UUID FK NULL → apis | |
| `attempt_count` | INT | |
| `fallback_used` | BOOL | |
| `total_response_time_ms` | INT | |
| `total_cost` | NUMERIC(12,6) | Sum of billable attempts |
| `request_masked`, `response_masked` | JSONB | `x-pii` fields masked |
| `error_code` | TEXT NULL | |
| `created_at` | TIMESTAMPTZ | |

### 4.9 `api_execution_logs` (one row per provider attempt)
| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | |
| `group_execution_id` | UUID FK → group_execution_logs | CASCADE |
| `org_id`, `group_id`, `api_id` | UUID FK | |
| `item_spec_version`, `api_spec_version` | INT | |
| `attempt_number` | INT | |
| `http_status_code` | INT NULL | NULL on timeout/network error |
| `outcome` | `attempt_outcome` | |
| `response_time_ms` | INT | |
| `cost` | NUMERIC(12,6) | 0 if outcome not in `billable_outcomes` |
| `request_masked` | JSONB | Transformer output (path/query/body); **auth headers never logged** |
| `response_masked` | JSONB | Decoded provider response, masked |
| `error_message` | TEXT NULL | |
| `created_at` | TIMESTAMPTZ | |

### 4.10 Indexes for analytics
- `group_execution_logs`: (`org_id`, `created_at`), (`org_id`, `group_id`, `created_at`)
- `api_execution_logs`: (`org_id`, `group_id`, `api_id`, `created_at`) → API in group; (`org_id`, `api_id`, `created_at`) → global API
- Both log tables are append-only and ready for monthly partitioning on `created_at` later.

---

## 5. Example rows (one scenario)

Org **Acme Fintech** builds group **`verify-aadhaar`**: Provider A (all inputs in body, rotating OAuth token) is primary, Provider B (path + query + body, static API key) is fallback. A call times out on A and succeeds on B.

> [!NOTE]
> Providers, URLs and fields are made up for illustration. IDs are shortened; real IDs are UUIDs.

### 5.1 `organizations`, `users`
```json
{ "id": "org_01", "name": "Acme Fintech", "slug": "acme-fintech",
  "org_api_key_prefix": "orch_live_7Kq2", "org_api_key_hash": "9f86d0…0a08",
  "settings": { "currency": "INR", "default_timeout_ms": 5000 } }
```
```json
{ "id": "usr_01", "org_id": "org_01", "email": "dev@acme.example", "name": "Dev One",
  "password_hash": "$argon2id$v=19$…", "role": "owner", "status": "active" }
```

### 5.2 `api_credentials` + `api_credential_tokens`
```json
{ "id": "cred_A", "org_id": "org_01", "name": "Provider A prod", "auth_type": "token_rotation",
  "spec": {
    "token_request": { "method": "POST", "url": "https://auth.kyc-a.example/oauth/token",
                       "headers": { "Content-Type": "application/json" },
                       "body": { "grant_type": "client_credentials",
                                 "client_id": "{{secret.client_id}}", "client_secret": "{{secret.client_secret}}" } },
    "extract": { "token": "access_token", "expires_in": "expires_in" },
    "default_ttl_sec": 3600, "refresh_buffer_sec": 60,
    "inject": { "in": "header", "name": "Authorization", "format": "Bearer {{token}}" } },
  "encrypted_secrets": "\\x8a3f…", "encryption_key_id": "k1" }
```
Decrypted `encrypted_secrets` (memory only): `{ "client_id": "…", "client_secret": "…" }`

```json
{ "id": "cred_B", "org_id": "org_01", "name": "Provider B prod", "auth_type": "api_key",
  "spec": { "inject": { "in": "header", "name": "x-api-key", "format": "{{secret.api_key}}" } },
  "encrypted_secrets": "\\x41c9…", "encryption_key_id": "k1" }
```
```json
{ "credential_id": "cred_A", "org_id": "org_01", "encrypted_token": "\\x77de…", "token_type": "Bearer",
  "fetched_at": "2026-11-17T12:00:00Z", "expires_at": "2026-11-17T13:00:00Z",
  "refresh_count": 14, "last_error": null }
```

### 5.3 `apis` — the input storage model

**Provider A** (all inputs in the JSON body):
```json
{ "id": "api_A", "org_id": "org_01", "name": "KYC A - Aadhaar Verify", "slug": "kyc-a-aadhaar",
  "kind": "http_api", "category": "kyc", "status": "active",
  "request_format": "json", "response_format": "json",
  "credential_id": "cred_A", "cost_per_call": 2.5, "cost_unit": "per_call",
  "billable_outcomes": ["succeeded", "http_4xx"],
  "spec_version": 1,
  "spec": {
    "spec_schema": 1,
    "request": {
      "method": "POST",
      "url": "https://api.kyc-a.example/v2/aadhaar/verify",
      "query": {},
      "headers": { "Content-Type": "application/json" },
      "body": { "id_number": "{{body.id_number}}", "full_name": "{{body.full_name}}",
                "dob": "{{body.dob}}", "consent": "Y" }
    },
    "inputs": [
      { "name": "id_number", "location": "body", "type": "string", "required": true, "pii": true, "example": "XXXXXXXX1234" },
      { "name": "full_name", "location": "body", "type": "string", "required": true, "example": "Ravi Kumar" },
      { "name": "dob", "location": "body", "type": "string", "format": "date:YYYY-MM-DD", "required": false, "example": "1990-05-21" }
    ],
    "response": {
      "success_status_codes": [200],
      "samples": {
        "success": { "status": "VALID", "txn_id": "A-778812", "data": { "verified_on": 1763373000000 } },
        "failures": [
          { "status": 400, "outcome": "http_4xx", "body": { "error": "INVALID_ID" } },
          { "status": 429, "outcome": "rate_limited", "body": { "error": "TOO_MANY_REQUESTS" } },
          { "status": 503, "outcome": "http_5xx", "body": { "error": "UPSTREAM_DOWN" } }
        ]
      }
    },
    "timeout_ms": 3000,
    "source_curl_sanitized": "curl -X POST https://api.kyc-a.example/v2/aadhaar/verify -H 'Authorization: Bearer {{auth.token}}' -d '{…}'"
  } }
```

**Provider B** (inputs spread across path, query and body):
```json
{ "id": "api_B", "slug": "kyc-b-idcheck", "kind": "http_api", "category": "kyc", "status": "active",
  "request_format": "json", "response_format": "json",
  "credential_id": "cred_B", "cost_per_call": 3.0, "cost_unit": "per_call", "billable_outcomes": ["succeeded"],
  "spec_version": 2,
  "spec": {
    "spec_schema": 1,
    "request": {
      "method": "POST",
      "url": "https://kyc-b.example/api/{{path.country}}/idcheck",
      "query": { "mode": "{{query.mode}}", "ref": "{{query.ref}}" },
      "headers": { "Content-Type": "application/json" },
      "body": { "doc": { "type": "{{body.doc_type}}", "number": "{{body.doc_number}}" },
                "holder": { "first": "{{body.first}}", "last": "{{body.last}}", "birth": "{{body.birth}}" } }
    },
    "inputs": [
      { "name": "country",    "location": "path",  "type": "string", "required": true },
      { "name": "mode",       "location": "query", "type": "string", "required": true, "enum": ["sync", "async"] },
      { "name": "ref",        "location": "query", "type": "string", "required": false },
      { "name": "doc_type",   "location": "body",  "type": "string", "required": true },
      { "name": "doc_number", "location": "body",  "type": "string", "required": true, "pii": true },
      { "name": "first",      "location": "body",  "type": "string", "required": true },
      { "name": "last",       "location": "body",  "type": "string", "required": true },
      { "name": "birth",      "location": "body",  "type": "string", "format": "date:DD/MM/YYYY" }
    ],
    "response": { "success_status_codes": [200, 201],
                  "samples": { "success": { "result": 1, "reference": 99812, "checked_at": "2026-11-17 18:20:11" },
                               "failures": [ { "status": 422, "outcome": "http_4xx", "body": { "result": 0, "reason": "DOC_MISMATCH" } } ] } },
    "timeout_ms": 5000
  } }
```

**How inputs are modelled** (the part that must survive new formats):

| Element | Rule |
|---|---|
| Placeholder | `{{<location>.<name>}}`. Locations: `path`, `query`, `header`, `body` now. `auth`/`secret`/`ctx` are system-provided. |
| Typed substitution | A placeholder that is the **whole value** keeps its type (`{{body.amount}}` → `500`). Inside a larger string it's stringified. Path/query values are URL-encoded. |
| `inputs[]` | One entry per placeholder: `name`, `location`, `type` (`string`, `number`, `integer`, `boolean`, `object`, `array`; later `file`), `required`, optional `format` (e.g. `date:DD/MM/YYYY`), `enum`, `pii`, `example`. The AI mapper reads this list. |
| Nested bodies | Placeholders can sit at any depth (`body.doc.number`). The input `name` stays flat; its position comes from the template. |
| Constants | Plain values in the template (`"consent": "Y"`) are sent as they are. |

### 5.4 `api_groups`
```json
{ "id": "grp_01", "org_id": "org_01", "name": "Verify Aadhaar", "slug": "verify-aadhaar",
  "interaction_mode": "stateless", "routing_strategy": "priority_failover",
  "fallback_on": ["timeout", "network_error", "http_5xx", "rate_limited", "circuit_open"],
  "status": "active", "spec_version": 3,
  "payload_structure": {
    "spec_schema": 1,
    "request": {
      "sample": { "aadhaar": "XXXXXXXX1234", "first_name": "Ravi", "last_name": "Kumar", "dob": "21-05-1990" },
      "schema": { "type": "object", "required": ["aadhaar", "first_name", "last_name"],
                  "properties": { "aadhaar": { "type": "string", "x-pii": true },
                                  "first_name": { "type": "string" }, "last_name": { "type": "string" },
                                  "dob": { "type": "string", "x-format": "date:DD-MM-YYYY" } } }
    },
    "response": {
      "sample": { "verified": true, "reference_id": "A-778812", "verified_at": "2026-11-17T10:30:00Z" },
      "schema": { "type": "object", "properties": { "verified": { "type": "boolean" },
                  "reference_id": { "type": "string" }, "verified_at": { "type": "string", "format": "date-time" } } }
    }
  } }
```

### 5.5 `api_group_items` (transformers)
Transformer output is always JSON keyed by location, matching the API's `inputs[]`.

```json
{ "id": "item_01", "group_id": "grp_01", "api_id": "api_A", "priority": 1, "enabled": true, "weight": 100,
  "spec_version": 2,
  "spec": {
    "spec_schema": 1,
    "request_transform": { "engine": "jsonata",
      "expr": "{ 'body': { 'id_number': $string(aadhaar), 'full_name': first_name & ' ' & last_name, 'dob': $formatDate(dob, 'DD-MM-YYYY', 'YYYY-MM-DD') } }" },
    "response_transform": { "engine": "jsonata",
      "success": "{ 'verified': body.status = 'VALID', 'reference_id': body.txn_id, 'verified_at': $formatDate(body.data.verified_on, 'epoch_ms', 'ISO8601') }",
      "error": "{ 'verified': false, 'error_code': body.error }" },
    "success_condition": null,
    "timeout_ms": null,
    "retry": { "count": 0 }
  },
  "prompt_history": [
    { "version": 1, "user_id": "usr_01", "at": "2026-11-17T10:22:00Z", "prompt": null, "note": "AI initial" },
    { "version": 2, "user_id": "usr_01", "at": "2026-11-17T10:25:00Z",
      "prompt": "merge first_name and last_name into full_name" } ] }
```
```json
{ "id": "item_02", "group_id": "grp_01", "api_id": "api_B", "priority": 2, "enabled": true, "weight": 100,
  "spec_version": 1,
  "spec": {
    "spec_schema": 1,
    "request_transform": { "engine": "jsonata",
      "expr": "{ 'path': { 'country': 'IN' }, 'query': { 'mode': 'sync', 'ref': $ctx.trace_id }, 'body': { 'doc_type': 'AADHAAR', 'doc_number': $string(aadhaar), 'first': first_name, 'last': last_name, 'birth': $formatDate(dob, 'DD-MM-YYYY', 'DD/MM/YYYY') } }" },
    "response_transform": { "engine": "jsonata",
      "success": "{ 'verified': body.result = 1, 'reference_id': $string(body.reference), 'verified_at': $formatDate(body.checked_at, 'YYYY-MM-DD HH:mm:ss', 'ISO8601') }",
      "error": "{ 'verified': false, 'error_code': body.reason }" },
    "success_condition": "body.result = 1",
    "timeout_ms": 4000,
    "retry": { "count": 0 }
  },
  "prompt_history": [ { "version": 1, "user_id": "usr_01", "at": "2026-11-17T10:23:00Z", "prompt": null, "note": "AI initial" } ] }
```

Rendered outbound request for Provider B:
```text
POST https://kyc-b.example/api/IN/idcheck?mode=sync&ref=trc_9001
x-api-key: <injected from cred_B>
Content-Type: application/json

{"doc":{"type":"AADHAAR","number":"XXXXXXXX1234"},"holder":{"first":"Ravi","last":"Kumar","birth":"21/05/1990"}}
```

### 5.6 Logs
```json
{ "id": "trc_9001", "org_id": "org_01", "group_id": "grp_01", "group_spec_version": 3, "source": "api",
  "idempotency_key": null, "status": "succeeded", "winning_api_id": "api_B",
  "attempt_count": 2, "fallback_used": true, "total_response_time_ms": 3420, "total_cost": 3.0,
  "request_masked":  { "aadhaar": "********1234", "first_name": "Ravi", "last_name": "Kumar", "dob": "21-05-1990" },
  "response_masked": { "verified": true, "reference_id": "99812", "verified_at": "2026-11-17T18:20:11Z" },
  "error_code": null, "created_at": "2026-11-17T12:50:41Z" }
```
```json
{ "id": "att_01", "group_execution_id": "trc_9001", "org_id": "org_01", "group_id": "grp_01", "api_id": "api_A",
  "item_spec_version": 2, "api_spec_version": 1, "attempt_number": 1,
  "http_status_code": null, "outcome": "timeout", "response_time_ms": 3000, "cost": 0,
  "request_masked": { "body": { "id_number": "********1234", "full_name": "Ravi Kumar", "dob": "1990-05-21" } },
  "response_masked": null, "error_message": "read timeout after 3000ms" }
```
```json
{ "id": "att_02", "group_execution_id": "trc_9001", "org_id": "org_01", "group_id": "grp_01", "api_id": "api_B",
  "item_spec_version": 1, "api_spec_version": 2, "attempt_number": 2,
  "http_status_code": 200, "outcome": "succeeded", "response_time_ms": 410, "cost": 3.0,
  "request_masked": { "path": { "country": "IN" }, "query": { "mode": "sync", "ref": "trc_9001" },
                      "body": { "doc_type": "AADHAAR", "doc_number": "********1234", "first": "Ravi", "last": "Kumar", "birth": "21/05/1990" } },
  "response_masked": { "result": 1, "reference": 99812, "checked_at": "2026-11-17 18:20:11" },
  "error_message": null }
```

---

## 6. Extending to future formats

The pipeline never changes; only the codec at each end does:

```text
client JSON ─► request_transform (JSONata, JSON→JSON) ─► {path, query, header, body}
            ─► render request.template ─► ENCODE by request_format ─► HTTP
HTTP ─► DECODE by response_format ─► JSON-shaped {status, headers, body}
     ─► response_transform (JSONata) ─► client JSON
```

Adding a format = `ALTER TYPE data_format ADD VALUE '<fmt>'` + one codec class (`encode(template, values) -> bytes`, `decode(bytes) -> json`) + a spec model for that format's `request` block. Transformers, routing, logging and analytics stay untouched. Existing rows keep working because their `spec_schema` and enum values don't change.

### 6.1 `form_urlencoded`
```json
"request_format": "form_urlencoded",
"spec": { "request": {
  "method": "POST", "url": "https://sms.example/send",
  "headers": {},
  "body": { "to": "{{body.phone}}", "text": "Your OTP is {{body.otp}}", "sender": "ACME" } } }
```
Body is a flat map; the codec URL-encodes it (`to=%2B9198…&text=Your+OTP+is+4821&sender=ACME`). `inputs[]` unchanged.

### 6.2 `multipart` (document upload for KYC)
```json
"request_format": "multipart",
"spec": { "request": {
  "method": "POST", "url": "https://doc.example/v1/upload",
  "body": { "parts": [
    { "name": "doc_type", "kind": "field", "value": "{{body.doc_type}}" },
    { "name": "front",    "kind": "file",  "value": "{{body.front_image}}", "content_type": "image/jpeg", "filename": "front.jpg" } ] } },
  "inputs": [ { "name": "front_image", "location": "body", "type": "file", "encoding": "base64", "required": true } ] }
```
New input `type: "file"` (client sends base64 or a URL); the codec builds the multipart body.

### 6.3 `xml` / SOAP
```json
"kind": "soap_api", "request_format": "xml", "response_format": "xml",
"spec": { "request": {
  "method": "POST", "url": "https://legacy-bank.example/ws",
  "headers": { "SOAPAction": "VerifyAccount" },
  "body": { "template": "<soap:Envelope …><soap:Body><VerifyAccount><Acct>{{body.account}}</Acct><IFSC>{{body.ifsc}}</IFSC></VerifyAccount></soap:Body></soap:Envelope>" } },
  "response": { "xml": { "namespaces": { "s": "http://schemas.xmlsoap.org/soap/envelope/" }, "arrays": ["Items.Item"] } } }
```
Body is a string template; placeholders are XML-escaped on render. The decoder turns XML into JSON (attributes as `@attr`, text as `#text`, listed paths forced into arrays), so `response_transform` still works on JSON.

### 6.4 GraphQL
```json
"kind": "graphql_api", "request_format": "json",
"spec": { "request": {
  "method": "POST", "url": "https://api.example/graphql",
  "body": { "query": "query($id: ID!) { verify(id: $id) { status ref } }",
            "variables": { "id": "{{body.id}}" } } },
  "response": { "success_when": "$not($exists(body.errors))" } }
```
Uses the JSON codec; `kind` selects an executor that treats a 200 response with `errors[]` as a failure.

### 6.5 New input locations / types
- New locations (`cookie`, `form`, `part`) are new values in the `inputs[].location` vocabulary, validated by the spec model; no table change.
- New types (`file`, `datetime`) extend `inputs[].type`.
- Bump `spec_schema` only when a change is incompatible; the loader upgrades old specs in code.

### 6.6 Future phases that touch the same tables
| Phase | Where it goes | Schema change |
|---|---|---|
| Pattern-based / regional routing (Phase 2) | `api_groups.spec.routing` (`key_path`, `match_mode`, `fallback_to_default`) + optional `api` override in client payload (`default` / pattern / slug) | add `match_patterns TEXT[] NULL` to `api_group_items` and `routing_key_matched TEXT NULL` to `group_execution_logs` |
| Payments: webhooks | `apis.spec.webhook` (`path`, `signature` rule, `status_map`) + `execution_status = processing_async` | none (enum value exists) |
| Payments: idempotency | `group_execution_logs.idempotency_key` (already unique) | none |
| LLMs: token cost | `cost_unit = per_1k_tokens` + `apis.spec.usage` (`input_tokens`/`output_tokens` paths); log in a `usage` JSONB column on `api_execution_logs` | add one column |
| New auth (mTLS, SigV4) | `auth_type` value + spec model + handler | enum value only |
| Go data plane | Reads `apis/api_groups/api_group_items/api_credentials` specs as they are | none |

---

## 7. Resolved Design Decisions (2026-11-17)
1. **User ↔ Org Membership:** One org has multiple users (`users.org_id` FK directly on `users`, single `user_role` enum).
2. **Organization Client API Key:** Single client API key on `organizations` (`org_api_key_prefix` + `org_api_key_hash`); individual provider API keys/tokens live in `api_credentials`.
3. **Database Hosting (MVP):** Supabase PostgreSQL (Free Tier) — SQLAlchemy `asyncpg` configured with `statement_cache_size=0` for Supabase pooler compatibility.

