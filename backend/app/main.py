from __future__ import annotations

from fastapi import Depends, FastAPI

from app.controllers.api_controller import router as api_router
from app.controllers.credential_controller import router as credential_router
from app.controllers.deps import get_current_org
from app.controllers.org_controller import router as org_router
from app.models.organization import Organization

app = FastAPI(title="API Orchestration Middleware")

app.include_router(org_router)
app.include_router(credential_router)
app.include_router(api_router)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/v1/org/verify")
async def verify_org_key(org: Organization = Depends(get_current_org)) -> dict[str, str]:
    return {"org_id": str(org.id), "slug": org.slug}
