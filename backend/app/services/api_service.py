from __future__ import annotations

import re
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.data.api_repository import ApiRepository
from app.data.credential_repository import CredentialRepository
from app.models.api import Api
from app.models.organization import User
from app.schemas.api import ApiCreateRequest, ApiResponse, ApiUpdateRequest
from app.schemas.payload_structure import ApiSpec


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug or "api"


class ApiService:
    def __init__(self, db: AsyncSession) -> None:
        self.repo = ApiRepository(db)
        self.cred_repo = CredentialRepository(db)

    async def create(self, user: User, request: ApiCreateRequest) -> ApiResponse:
        slug = _slugify(request.slug or request.name)
        if await self.repo.get_by_slug(user.org_id, slug) is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="API slug already exists in organization",
            )

        if request.credential_id is not None:
            if await self.cred_repo.get_by_id(user.org_id, request.credential_id) is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Credential not found")

        try:
            spec = ApiSpec.model_validate(request.payload_structure)
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))

        api = Api(
            org_id=user.org_id,
            name=request.name,
            slug=slug,
            kind=request.kind,
            category=request.category,
            status=request.status,
            request_format=request.request_format,
            response_format=request.response_format,
            credential_id=request.credential_id,
            cost_per_call=request.cost_per_call,
            cost_unit=request.cost_unit,
            billable_outcomes=request.billable_outcomes,
            payload_structure=spec.model_dump(),
            spec_version=1,
            created_by=user.id,
            updated_by=user.id,
        )
        api = await self.repo.create(api)
        return ApiResponse.model_validate(api)

    async def list_by_org(self, org_id: UUID) -> list[ApiResponse]:
        apis = await self.repo.list_by_org(org_id)
        return [ApiResponse.model_validate(api) for api in apis]

    async def get_by_id(self, org_id: UUID, api_id: UUID) -> ApiResponse:
        api = await self.repo.get_by_id(org_id, api_id)
        if api is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="API not found")
        return ApiResponse.model_validate(api)

    async def update(self, user: User, api_id: UUID, request: ApiUpdateRequest) -> ApiResponse:
        api_row = await self.repo.get_by_id(user.org_id, api_id)
        if api_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="API not found")

        if request.name is not None:
            api_row.name = request.name
        if request.category is not None:
            api_row.category = request.category
        if request.status is not None:
            api_row.status = request.status
        if request.cost_per_call is not None:
            api_row.cost_per_call = request.cost_per_call
        if request.cost_unit is not None:
            api_row.cost_unit = request.cost_unit
        if request.billable_outcomes is not None:
            api_row.billable_outcomes = request.billable_outcomes

        if "credential_id" in request.model_fields_set:
            if request.credential_id is not None:
                if await self.cred_repo.get_by_id(user.org_id, request.credential_id) is None:
                    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Credential not found")
            api_row.credential_id = request.credential_id

        if request.payload_structure is not None:
            try:
                new_spec = ApiSpec.model_validate(request.payload_structure).model_dump()
            except Exception as exc:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
            if new_spec != api_row.payload_structure:
                api_row.payload_structure = new_spec
                api_row.spec_version += 1

        api_row.updated_by = user.id
        api_row = await self.repo.save(api_row)
        return ApiResponse.model_validate(api_row)

    async def delete(self, user: User, api_id: UUID) -> None:
        api_row = await self.repo.get_by_id(user.org_id, api_id)
        if api_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="API not found")
        await self.repo.soft_delete(api_row, deleted_by=user.id)
