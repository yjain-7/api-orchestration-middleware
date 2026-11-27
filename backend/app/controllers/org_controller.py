from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.controllers.deps import get_current_user, require_admin_or_owner
from app.core.database import get_db
from app.models.organization import User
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
from app.services.org_service import OrgService

router = APIRouter(prefix="/admin/v1", tags=["admin-auth-org"])


@router.post("/auth/register", response_model=OrgRegisterResponse, status_code=status.HTTP_201_CREATED)
async def register_org(
    request: OrgRegisterRequest,
    db: AsyncSession = Depends(get_db),
) -> OrgRegisterResponse:
    return await OrgService(db).register_org(request)


@router.post("/auth/login", response_model=OrgLoginResponse)
async def login_org(
    request: OrgLoginRequest,
    db: AsyncSession = Depends(get_db),
) -> OrgLoginResponse:
    return await OrgService(db).login(request)


@router.get("/org", response_model=OrgSummary)
async def get_org(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> OrgSummary:
    return await OrgService(db).get_org(current_user.org_id)


@router.post("/org/users", response_model=UserSummary, status_code=status.HTTP_201_CREATED)
async def create_org_user(
    request: OrgUserCreateRequest,
    current_user: User = Depends(require_admin_or_owner),
    db: AsyncSession = Depends(get_db),
) -> UserSummary:
    return await OrgService(db).create_user(current_user.org_id, request)


@router.post("/org/api-key/rotate", response_model=OrgApiKeyRotateResponse)
async def rotate_org_api_key(
    current_user: User = Depends(require_admin_or_owner),
    db: AsyncSession = Depends(get_db),
) -> OrgApiKeyRotateResponse:
    return await OrgService(db).rotate_api_key(current_user.org_id)
