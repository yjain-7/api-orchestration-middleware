from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from app.models.enums import AuthType


class CredentialCreateRequest(BaseModel):
    name: str = Field(min_length=1)
    auth_type: AuthType
    payload_structure: dict[str, Any] = Field(default_factory=dict)
    secrets: dict[str, Any] = Field(default_factory=dict)


class CredentialResponse(BaseModel):
    id: UUID
    org_id: UUID
    name: str
    auth_type: AuthType
    payload_structure: dict[str, Any]
    secret_keys: list[str]
    encryption_key_id: str
    created_at: datetime
    updated_at: datetime


class CredentialTestTokenResponse(BaseModel):
    credential_id: UUID
    auth_type: AuthType
    status: str = "ok"
    token_preview: str | None = None
    expires_at: datetime | None = None
