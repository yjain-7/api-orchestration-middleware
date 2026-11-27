from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import (
    ApiCategory,
    ApiKind,
    AttemptOutcome,
    AuthType,
    ConfigStatus,
    CostUnit,
    DataFormat,
)
from app.schemas.payload_structure import ApiSpec


class DetectedAuthHint(BaseModel):
    auth_type: AuthType = AuthType.none
    header_name: str | None = None
    inject_format: str | None = None
    extracted_secrets: dict[str, str] = Field(default_factory=dict)


class ParsedCurlResult(BaseModel):
    spec: ApiSpec
    authentication: dict[str, Any] = Field(default_factory=dict)
    detected_auth: DetectedAuthHint = Field(default_factory=DetectedAuthHint)
    detected_request_format: Literal["json", "form_urlencoded", "multipart"] = "json"


class ParseCurlRequest(BaseModel):
    curl_command: str = Field(min_length=5)
    constant_fields: list[str] = Field(default_factory=list)
    pii_fields: list[str] = Field(default_factory=list)
    detect_path_params: bool = False
    timeout_ms: int = Field(default=5000, gt=0, le=60000)


class ApiCreateRequest(BaseModel):
    name: str = Field(min_length=1)
    slug: str | None = None
    kind: ApiKind = ApiKind.http_api
    category: ApiCategory
    status: ConfigStatus = ConfigStatus.draft
    request_format: DataFormat = DataFormat.json
    response_format: DataFormat = DataFormat.json
    credential_id: UUID | None = None
    cost_per_call: Decimal = Decimal("0")
    cost_unit: CostUnit = CostUnit.per_call
    billable_outcomes: list[AttemptOutcome] = Field(default_factory=lambda: [AttemptOutcome.succeeded])
    payload_structure: dict[str, Any]


class ApiUpdateRequest(BaseModel):
    name: str | None = None
    category: ApiCategory | None = None
    status: ConfigStatus | None = None
    credential_id: UUID | None = None
    cost_per_call: Decimal | None = None
    cost_unit: CostUnit | None = None
    billable_outcomes: list[AttemptOutcome] | None = None
    payload_structure: dict[str, Any] | None = None


class ApiResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    org_id: UUID
    name: str
    slug: str
    kind: ApiKind
    category: ApiCategory
    status: ConfigStatus
    request_format: DataFormat
    response_format: DataFormat
    credential_id: UUID | None
    cost_per_call: Decimal
    cost_unit: CostUnit
    billable_outcomes: list[AttemptOutcome]
    payload_structure: dict[str, Any]
    spec_version: int
    created_at: datetime
    updated_at: datetime
