from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import AttemptOutcome, AuthType


class CredentialInjectRule(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    in_: Literal["header", "query", "body"] = Field(alias="in", default="header")
    name: str
    format: str


class TokenRequestSpec(BaseModel):
    method: str = "POST"
    url: str
    headers: dict[str, str] = Field(default_factory=dict)
    body: dict[str, Any] = Field(default_factory=dict)


class TokenExtractSpec(BaseModel):
    token: str = "access_token"
    expires_in: str | None = "expires_in"


class CredentialSpec(BaseModel):
    inject: CredentialInjectRule | None = None
    token_request: TokenRequestSpec | None = None
    extract: TokenExtractSpec | None = None
    default_ttl_sec: int = 3600
    refresh_buffer_sec: int = 60

    @classmethod
    def validate_credential_spec(cls, auth_type: AuthType, raw_spec: dict[str, Any]) -> CredentialSpec:
        spec = cls.model_validate(raw_spec)
        if auth_type == AuthType.token_rotation:
            if not (spec.token_request and spec.extract and spec.inject):
                raise ValueError("token_rotation requires token_request, extract, and inject")
        elif auth_type in (AuthType.api_key, AuthType.bearer_token, AuthType.basic_auth):
            if not spec.inject:
                raise ValueError(f"{auth_type} requires inject rule")
        return spec


class ApiRequestTemplate(BaseModel):
    method: str
    url: str
    query: dict[str, Any] = Field(default_factory=dict)
    headers: dict[str, str | list[str]] = Field(default_factory=dict)
    cookies: dict[str, str] = Field(default_factory=dict)
    authentication: dict[str, Any] = Field(default_factory=dict)
    content_type: str | None = None
    body: Any = None


class ApiInputField(BaseModel):
    name: str
    location: Literal["path", "query", "header", "cookie", "body"]
    type: Literal["string", "number", "integer", "boolean", "object", "array", "null"] = "string"
    required: bool = True
    format: str | None = None
    enum: list[Any] | None = None
    pii: bool = False
    example: Any = None


class ApiFailureSample(BaseModel):
    status: int
    outcome: AttemptOutcome
    body: dict[str, Any] = Field(default_factory=dict)


class ApiResponseSamples(BaseModel):
    success: dict[str, Any] = Field(default_factory=dict)
    failures: list[ApiFailureSample] = Field(default_factory=list)


class ApiResponseContract(BaseModel):
    success_status_codes: list[int] = Field(default_factory=lambda: [200])
    samples: ApiResponseSamples = Field(default_factory=ApiResponseSamples)


class ApiSpec(BaseModel):
    spec_schema: int = 1
    request: ApiRequestTemplate
    inputs: list[ApiInputField] = Field(default_factory=list)
    response: ApiResponseContract = Field(default_factory=ApiResponseContract)
    timeout_ms: int = Field(default=5000, gt=0, le=60000)
    source_curl_sanitized: str | None = None


class GroupPayloadContract(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    sample: dict[str, Any]
    schema_: dict[str, Any] = Field(default_factory=dict, alias="schema")


class ApiGroupSpec(BaseModel):
    spec_schema: int = 1
    request: GroupPayloadContract
    response: GroupPayloadContract


class RequestTransformSpec(BaseModel):
    engine: Literal["jsonata"] = "jsonata"
    expr: str


class ResponseTransformSpec(BaseModel):
    engine: Literal["jsonata"] = "jsonata"
    success: str
    error: str | None = None


class RetrySpec(BaseModel):
    count: int = Field(default=0, ge=0, le=5)


class ApiGroupItemSpec(BaseModel):
    spec_schema: int = 1
    request_transform: RequestTransformSpec
    response_transform: ResponseTransformSpec
    success_condition: str | None = None
    timeout_ms: int | None = None
    retry: RetrySpec = Field(default_factory=lambda: RetrySpec(count=0))
