from __future__ import annotations

import re
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import (
    create_access_token,
    generate_org_api_key,
    hash_password,
    verify_password,
)
from app.data.org_repository import OrgRepository
from app.models.base import utc_now
from app.models.enums import UserRole, UserStatus
from app.models.organization import Organization, User
from app.schemas.org import (
    OrgApiKeyRotateResponse,
    OrgLoginRequest,
    OrgLoginResponse,
    OrgRegisterRequest,
    OrgRegisterResponse,
    OrgSummary,
    OrgUserCreateRequest,
    UserSummary,
)


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug or "org"


class OrgService:
    def __init__(self, db: AsyncSession) -> None:
        self.repo = OrgRepository(db)

    async def register_org(self, request: OrgRegisterRequest) -> OrgRegisterResponse:
        slug = _slugify(request.org_slug or request.org_name)
        email = str(request.email).lower()

        if await self.repo.get_user_by_email(email) is not None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email already registered")

        if await self.repo.get_org_by_slug(slug) is not None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Organization slug already exists")

        full_key, prefix, key_hash = generate_org_api_key()
        org = Organization(
            name=request.org_name,
            slug=slug,
            org_api_key_prefix=prefix,
            org_api_key_hash=key_hash,
            settings={},
        )
        owner = User(
            email=email,
            name=request.name,
            password_hash=hash_password(request.password),
            role=UserRole.owner,
            status=UserStatus.active,
        )
        org, owner = await self.repo.create_org_and_owner(org, owner)

        token = create_access_token(user_id=owner.id, org_id=org.id, role=owner.role.value)
        return OrgRegisterResponse(
            access_token=token,
            user=UserSummary.model_validate(owner),
            org=OrgSummary.model_validate(org),
            org_api_key=full_key,
        )

    async def login(self, request: OrgLoginRequest) -> OrgLoginResponse:
        user = await self.repo.get_user_by_email(str(request.email).lower())
        if user is None or not verify_password(request.password, user.password_hash):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")

        if user.status != UserStatus.active:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Inactive user account")

        user.last_login_at = utc_now()
        await self.repo.save(user)

        token = create_access_token(user_id=user.id, org_id=user.org_id, role=user.role.value)
        return OrgLoginResponse(
            access_token=token,
            user=UserSummary.model_validate(user),
        )

    async def get_org(self, org_id: UUID) -> OrgSummary:
        org = await self.repo.get_org_by_id(org_id)
        if org is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found")
        return OrgSummary.model_validate(org)

    async def create_user(self, org_id: UUID, request: OrgUserCreateRequest) -> UserSummary:
        email = str(request.email).lower()
        if await self.repo.get_user_by_email(email) is not None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email already registered")

        user = User(
            org_id=org_id,
            email=email,
            name=request.name,
            password_hash=hash_password(request.password),
            role=request.role,
            status=UserStatus.active,
        )
        user = await self.repo.create_user(user)
        return UserSummary.model_validate(user)

    async def rotate_api_key(self, org_id: UUID) -> OrgApiKeyRotateResponse:
        org = await self.repo.get_org_by_id(org_id)
        if org is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found")

        full_key, prefix, key_hash = generate_org_api_key()
        org.org_api_key_prefix = prefix
        org.org_api_key_hash = key_hash
        await self.repo.save(org)
        return OrgApiKeyRotateResponse(org_api_key=full_key, org_api_key_prefix=prefix)
