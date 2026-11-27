from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.models.enums import UserRole, UserStatus


class OrgRegisterRequest(BaseModel):
    org_name: str = Field(min_length=1)
    org_slug: str | None = None
    email: EmailStr
    name: str = Field(min_length=1)
    password: str = Field(min_length=8)


class OrgLoginRequest(BaseModel):
    email: EmailStr
    password: str


class OrgUserCreateRequest(BaseModel):
    email: EmailStr
    name: str = Field(min_length=1)
    password: str = Field(min_length=8)
    role: UserRole = UserRole.member


class UserSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    name: str
    role: UserRole
    status: UserStatus
    org_id: UUID


class OrgSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    slug: str
    org_api_key_prefix: str
    settings: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class OrgRegisterResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserSummary
    org: OrgSummary
    org_api_key: str


class OrgLoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserSummary


class OrgApiKeyRotateResponse(BaseModel):
    org_api_key: str
    org_api_key_prefix: str
