from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.api import Api
from app.models.base import utc_now


class ApiRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_by_slug(self, org_id: UUID, slug: str) -> Api | None:
        result = await self.db.execute(
            select(Api).where(Api.org_id == org_id, Api.slug == slug)
        )
        return result.scalar_one_or_none()

    async def get_by_id(self, org_id: UUID, api_id: UUID) -> Api | None:
        result = await self.db.execute(
            select(Api).where(
                Api.id == api_id,
                Api.org_id == org_id,
                Api.deleted_at.is_(None),
            )
        )
        return result.scalar_one_or_none()

    async def list_by_org(self, org_id: UUID) -> list[Api]:
        result = await self.db.execute(
            select(Api)
            .where(Api.org_id == org_id, Api.deleted_at.is_(None))
            .order_by(Api.created_at.desc())
        )
        return list(result.scalars().all())

    async def create(self, api: Api) -> Api:
        self.db.add(api)
        await self.db.commit()
        await self.db.refresh(api)
        return api

    async def save(self, api: Api) -> Api:
        await self.db.commit()
        await self.db.refresh(api)
        return api

    async def soft_delete(self, api: Api, deleted_by: UUID) -> None:
        api.deleted_at = utc_now()
        api.updated_by = deleted_by
        await self.db.commit()
