from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.vault import decrypt_json, encrypt_json
from app.data.credential_repository import CredentialRepository
from app.models.credential import ApiCredential
from app.models.enums import AuthType
from app.models.organization import User
from app.schemas.credential import (
    CredentialCreateRequest,
    CredentialResponse,
    CredentialTestTokenResponse,
)
from app.schemas.payload_structure import CredentialSpec
from app.services.auth_manager import AuthManager


class CredentialService:
    def __init__(self, db: AsyncSession, auth_manager: AuthManager | None = None) -> None:
        self.db = db
        self.repo = CredentialRepository(db)
        self.auth_manager = auth_manager or AuthManager()

    async def create(self, user: User, request: CredentialCreateRequest) -> CredentialResponse:
        try:
            spec = CredentialSpec.validate_credential_spec(request.auth_type, request.payload_structure)
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))

        encrypted_blob, key_id = encrypt_json(request.secrets)
        cred = ApiCredential(
            org_id=user.org_id,
            name=request.name,
            auth_type=request.auth_type,
            payload_structure=spec.model_dump(by_alias=True, exclude_none=True),
            encrypted_secrets=encrypted_blob,
            encryption_key_id=key_id,
            created_by=user.id,
            updated_by=user.id,
        )
        cred = await self.repo.create(cred)
        return CredentialResponse(
            id=cred.id,
            org_id=cred.org_id,
            name=cred.name,
            auth_type=cred.auth_type,
            payload_structure=cred.payload_structure,
            secret_keys=sorted(request.secrets.keys()),
            encryption_key_id=cred.encryption_key_id,
            created_at=cred.created_at,
            updated_at=cred.updated_at,
        )

    async def list_by_org(self, org_id: UUID) -> list[CredentialResponse]:
        creds = await self.repo.list_by_org(org_id)
        return [
            CredentialResponse(
                id=cred.id,
                org_id=cred.org_id,
                name=cred.name,
                auth_type=cred.auth_type,
                payload_structure=cred.payload_structure,
                secret_keys=sorted(decrypt_json(cred.encrypted_secrets).keys()),
                encryption_key_id=cred.encryption_key_id,
                created_at=cred.created_at,
                updated_at=cred.updated_at,
            )
            for cred in creds
        ]

    async def test_token(self, org_id: UUID, credential_id: UUID) -> CredentialTestTokenResponse:
        cred = await self.repo.get_by_id(org_id, credential_id)
        if cred is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Credential not found")

        if cred.auth_type == AuthType.token_rotation:
            try:
                cached = await self.auth_manager.get_or_refresh_token(self.db, cred, force_refresh=True)
            except Exception as exc:
                raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))

            preview = f"{cached.token[:4]}...{cached.token[-2:]}" if len(cached.token) > 6 else "***"
            return CredentialTestTokenResponse(
                credential_id=cred.id,
                auth_type=cred.auth_type,
                token_preview=preview,
                expires_at=cached.expires_at,
            )

        await self.auth_manager.apply_auth(self.db, cred, "https://test.local", {}, {}, None)
        return CredentialTestTokenResponse(
            credential_id=cred.id,
            auth_type=cred.auth_type,
            status="ok",
        )

    async def delete(self, user: User, credential_id: UUID) -> None:
        cred = await self.repo.get_by_id(user.org_id, credential_id)
        if cred is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Credential not found")
        await self.repo.soft_delete(cred, deleted_by=user.id)
