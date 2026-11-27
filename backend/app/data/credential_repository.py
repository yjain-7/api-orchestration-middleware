from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.base import utc_now
from app.models.credential import ApiCredential, ApiCredentialToken


class CredentialRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def create(self, cred: ApiCredential) -> ApiCredential:
        self.db.add(cred)
        await self.db.commit()
        await self.db.refresh(cred)
        return cred

    async def list_by_org(self, org_id: UUID) -> list[ApiCredential]:
        result = await self.db.execute(
            select(ApiCredential)
            .where(ApiCredential.org_id == org_id, ApiCredential.deleted_at.is_(None))
            .order_by(ApiCredential.created_at.desc())
        )
        return list(result.scalars().all())

    async def get_by_id(self, org_id: UUID, credential_id: UUID) -> ApiCredential | None:
        result = await self.db.execute(
            select(ApiCredential).where(
                ApiCredential.id == credential_id,
                ApiCredential.org_id == org_id,
                ApiCredential.deleted_at.is_(None),
            )
        )
        return result.scalar_one_or_none()

    async def soft_delete(self, cred: ApiCredential, deleted_by: UUID) -> None:
        cred.deleted_at = utc_now()
        cred.updated_by = deleted_by
        await self.db.commit()

    async def get_token(self, credential_id: UUID) -> ApiCredentialToken | None:
        result = await self.db.execute(
            select(ApiCredentialToken).where(ApiCredentialToken.credential_id == credential_id)
        )
        return result.scalar_one_or_none()

    async def upsert_token(
        self,
        credential_id: UUID,
        org_id: UUID,
        encrypted_token: bytes,
        token_type: str,
        fetched_at: datetime,
        expires_at: datetime,
    ) -> ApiCredentialToken:
        row = await self.get_token(credential_id)
        if row is None:
            row = ApiCredentialToken(
                credential_id=credential_id,
                org_id=org_id,
                encrypted_token=encrypted_token,
                token_type=token_type,
                fetched_at=fetched_at,
                expires_at=expires_at,
                refresh_count=1,
                last_error=None,
            )
            self.db.add(row)
        else:
            row.encrypted_token = encrypted_token
            row.token_type = token_type
            row.fetched_at = fetched_at
            row.expires_at = expires_at
            row.refresh_count += 1
            row.last_error = None
        await self.db.commit()
        await self.db.refresh(row)
        return row

    async def record_token_error(self, credential_id: UUID, error_message: str) -> None:
        row = await self.get_token(credential_id)
        if row is not None:
            row.last_error = error_message
            await self.db.commit()

    async def expire_token(self, credential_id: UUID) -> None:
        row = await self.get_token(credential_id)
        if row is not None:
            row.expires_at = utc_now() - timedelta(seconds=1)
            await self.db.commit()

    async def acquire_pg_advisory_lock(self, credential_id: UUID) -> None:
        try:
            bind = self.db.get_bind()
            if bind is not None and bind.dialect.name == "postgresql":
                lock_key = credential_id.int & 0x7FFFFFFFFFFFFFFF
                await self.db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": lock_key})
        except Exception:
            pass
