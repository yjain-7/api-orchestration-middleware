from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.controllers.deps import get_current_user
from app.core.database import get_db
from app.models.organization import User
from app.schemas.api import (
    ApiCreateRequest,
    ApiResponse,
    ApiUpdateRequest,
    ParseCurlRequest,
    ParsedCurlResult,
)
from app.services.api_service import ApiService
from app.services.curl_parser import parse_curl_command

router = APIRouter(prefix="/admin/v1/apis", tags=["admin-apis"])


@router.post("/parse-curl", response_model=ParsedCurlResult)
async def parse_curl(
    request: ParseCurlRequest,
    current_user: User = Depends(get_current_user),
) -> ParsedCurlResult:
    try:
        return parse_curl_command(
            request.curl_command,
            constant_fields=request.constant_fields,
            pii_fields=request.pii_fields,
            detect_path_params=request.detect_path_params,
            timeout_ms=request.timeout_ms,
        )
    except (ValueError, ValidationError) as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))


@router.post("", response_model=ApiResponse, status_code=status.HTTP_201_CREATED)
async def create_api(
    request: ApiCreateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    return await ApiService(db).create(current_user, request)


@router.get("", response_model=list[ApiResponse])
async def list_apis(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ApiResponse]:
    return await ApiService(db).list_by_org(current_user.org_id)


@router.get("/{api_id}", response_model=ApiResponse)
async def get_api(
    api_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    return await ApiService(db).get_by_id(current_user.org_id, api_id)


@router.patch("/{api_id}", response_model=ApiResponse)
async def update_api(
    api_id: UUID,
    request: ApiUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    return await ApiService(db).update(current_user, api_id, request)


@router.delete("/{api_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_api(
    api_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    await ApiService(db).delete(current_user, api_id)
