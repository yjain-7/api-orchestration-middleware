from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.controllers.deps import get_current_user
from app.core.database import get_db
from app.models.organization import User
from app.schemas.credential import (
    CredentialCreateRequest,
    CredentialResponse,
    CredentialTestTokenResponse,
)
from app.services.credential_service import CredentialService

router = APIRouter(prefix="/admin/v1/credentials", tags=["admin-credentials"])


@router.post("", response_model=CredentialResponse, status_code=status.HTTP_201_CREATED)
async def create_credential(
    request: CredentialCreateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CredentialResponse:
    return await CredentialService(db).create(current_user, request)


@router.get("", response_model=list[CredentialResponse])
async def list_credentials(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[CredentialResponse]:
    return await CredentialService(db).list_by_org(current_user.org_id)


@router.post("/{credential_id}/test-token", response_model=CredentialTestTokenResponse)
async def test_credential_token(
    credential_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CredentialTestTokenResponse:
    return await CredentialService(db).test_token(current_user.org_id, credential_id)


@router.delete("/{credential_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_credential(
    credential_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    await CredentialService(db).delete(current_user, credential_id)
