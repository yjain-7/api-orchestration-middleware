from __future__ import annotations

from uuid import UUID
from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import (
    decode_access_token,
    extract_org_api_key_prefix,
    verify_org_api_key,
)
from app.models.enums import UserRole, UserStatus
from app.models.tables import Organization, User

http_bearer = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(http_bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    if credentials is None or not credentials.credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing authentication token")
    try:
        payload = decode_access_token(credentials.credentials)
        user_id = UUID(str(payload["sub"]))
    except Exception:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None or user.status != UserStatus.active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Inactive or missing user")
    return user


async def require_admin_or_owner(
    current_user: User = Depends(get_current_user),
) -> User:
    if current_user.role not in (UserRole.owner, UserRole.admin):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin or owner role required")
    return current_user


async def get_current_org(
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    credentials: HTTPAuthorizationCredentials | None = Depends(http_bearer),
    db: AsyncSession = Depends(get_db),
) -> Organization:
    raw_key = x_api_key or (credentials.credentials if credentials else None)
    if not raw_key:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing organization API key")

    prefix = extract_org_api_key_prefix(raw_key)
    if not prefix:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid organization API key format")

    result = await db.execute(select(Organization).where(Organization.org_api_key_prefix == prefix))
    orgs = result.scalars().all()
    for org in orgs:
        if verify_org_api_key(raw_key, org.org_api_key_hash):
            return org

    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid organization API key")
