from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.organization import Organization, User


class OrgRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_user_by_id(self, user_id: UUID) -> User | None:
        result = await self.db.execute(select(User).where(User.id == user_id))
        return result.scalar_one_or_none()

    async def get_user_by_email(self, email: str) -> User | None:
        result = await self.db.execute(select(User).where(User.email == email))
        return result.scalar_one_or_none()

    async def get_org_by_id(self, org_id: UUID) -> Organization | None:
        result = await self.db.execute(select(Organization).where(Organization.id == org_id))
        return result.scalar_one_or_none()

    async def get_org_by_slug(self, slug: str) -> Organization | None:
        result = await self.db.execute(select(Organization).where(Organization.slug == slug))
        return result.scalar_one_or_none()

    async def get_orgs_by_api_key_prefix(self, prefix: str) -> list[Organization]:
        result = await self.db.execute(
            select(Organization).where(Organization.org_api_key_prefix == prefix)
        )
        return list(result.scalars().all())

    async def create_org_and_owner(self, org: Organization, owner: User) -> tuple[Organization, User]:
        self.db.add(org)
        await self.db.flush()
        owner.org_id = org.id
        self.db.add(owner)
        await self.db.commit()
        await self.db.refresh(org)
        await self.db.refresh(owner)
        return org, owner

    async def create_user(self, user: User) -> User:
        self.db.add(user)
        await self.db.commit()
        await self.db.refresh(user)
        return user

    async def save(self, entity: Organization | User) -> None:
        await self.db.commit()
        await self.db.refresh(entity)
