from __future__ import annotations

from fastapi import Depends, FastAPI

from app.api.admin.orgs import router as org_router
from app.api.deps import get_current_org
from app.models.tables import Organization

app = FastAPI(title="API Orchestration Middleware")

app.include_router(org_router)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/v1/org/verify")
async def verify_org_key(org: Organization = Depends(get_current_org)) -> dict[str, str]:
    return {"org_id": str(org.id), "slug": org.slug}
