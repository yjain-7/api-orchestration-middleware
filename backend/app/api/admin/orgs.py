from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_admin_or_owner
from app.core.database import get_db
from app.core.security import (
    create_access_token,
    generate_org_api_key,
    hash_password,
    verify_password,
)
from app.models.enums import UserRole, UserStatus
from app.models.tables import Organization, User

router = APIRouter(prefix="/admin/v1", tags=["admin-auth-org"])


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug or "org"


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
    id: UUID
    email: str
    name: str
    role: UserRole
    status: UserStatus
    org_id: UUID


class OrgSummary(BaseModel):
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


@router.post("/auth/register", response_model=OrgRegisterResponse, status_code=status.HTTP_201_CREATED)
async def register_org(
    request: OrgRegisterRequest,
    db: AsyncSession = Depends(get_db),
) -> OrgRegisterResponse:
    slug = _slugify(request.org_slug or request.org_name)

    existing_email = await db.execute(select(User).where(User.email == str(request.email).lower()))
    if existing_email.scalar_one_or_none() is not None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email already registered")

    existing_slug = await db.execute(select(Organization).where(Organization.slug == slug))
    if existing_slug.scalar_one_or_none() is not None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Organization slug already exists")

    full_key, prefix, key_hash = generate_org_api_key()
    org = Organization(
        name=request.org_name,
        slug=slug,
        org_api_key_prefix=prefix,
        org_api_key_hash=key_hash,
        settings={},
    )
    db.add(org)
    await db.flush()

    user = User(
        org_id=org.id,
        email=str(request.email).lower(),
        name=request.name,
        password_hash=hash_password(request.password),
        role=UserRole.owner,
        status=UserStatus.active,
    )
    db.add(user)
    await db.commit()
    await db.refresh(org)
    await db.refresh(user)

    token = create_access_token(user_id=user.id, org_id=org.id, role=user.role.value)
    return OrgRegisterResponse(
        access_token=token,
        user=UserSummary(
            id=user.id,
            email=user.email,
            name=user.name,
            role=user.role,
            status=user.status,
            org_id=user.org_id,
        ),
        org=OrgSummary(
            id=org.id,
            name=org.name,
            slug=org.slug,
            org_api_key_prefix=org.org_api_key_prefix,
            settings=org.settings,
            created_at=org.created_at,
        ),
        org_api_key=full_key,
    )


@router.post("/auth/login", response_model=OrgLoginResponse)
async def login_org(
    request: OrgLoginRequest,
    db: AsyncSession = Depends(get_db),
) -> OrgLoginResponse:
    result = await db.execute(select(User).where(User.email == str(request.email).lower()))
    user = result.scalar_one_or_none()
    if user is None or not verify_password(request.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")

    if user.status != UserStatus.active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Inactive user account")

    user.last_login_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(user)

    token = create_access_token(user_id=user.id, org_id=user.org_id, role=user.role.value)
    return OrgLoginResponse(
        access_token=token,
        user=UserSummary(
            id=user.id,
            email=user.email,
            name=user.name,
            role=user.role,
            status=user.status,
            org_id=user.org_id,
        ),
    )


@router.get("/org", response_model=OrgSummary)
async def get_org(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> OrgSummary:
    result = await db.execute(select(Organization).where(Organization.id == current_user.org_id))
    org = result.scalar_one_or_none()
    if org is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found")
    return OrgSummary(
        id=org.id,
        name=org.name,
        slug=org.slug,
        org_api_key_prefix=org.org_api_key_prefix,
        settings=org.settings,
        created_at=org.created_at,
    )


@router.post("/org/users", response_model=UserSummary, status_code=status.HTTP_201_CREATED)
async def create_org_user(
    request: OrgUserCreateRequest,
    current_user: User = Depends(require_admin_or_owner),
    db: AsyncSession = Depends(get_db),
) -> UserSummary:
    existing = await db.execute(select(User).where(User.email == str(request.email).lower()))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email already registered")

    user = User(
        org_id=current_user.org_id,
        email=str(request.email).lower(),
        name=request.name,
        password_hash=hash_password(request.password),
        role=request.role,
        status=UserStatus.active,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)

    return UserSummary(
        id=user.id,
        email=user.email,
        name=user.name,
        role=user.role,
        status=user.status,
        org_id=user.org_id,
    )


@router.post("/org/api-key/rotate", response_model=OrgApiKeyRotateResponse)
async def rotate_org_api_key(
    current_user: User = Depends(require_admin_or_owner),
    db: AsyncSession = Depends(get_db),
) -> OrgApiKeyRotateResponse:
    result = await db.execute(select(Organization).where(Organization.id == current_user.org_id))
    org = result.scalar_one_or_none()
    if org is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found")

    full_key, prefix, key_hash = generate_org_api_key()
    org.org_api_key_prefix = prefix
    org.org_api_key_hash = key_hash
    await db.commit()

    return OrgApiKeyRotateResponse(org_api_key=full_key, org_api_key_prefix=prefix)
