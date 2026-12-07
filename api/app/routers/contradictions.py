"""Policy-practice contradictions (feature 10)."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.auth import Principal
from app.ratelimit import rate_limit
from app.services import contradictions

router = APIRouter(tags=["contradictions"], dependencies=[Depends(rate_limit)])


@router.get("/contradictions")
async def list_contradictions(principal: Principal = Depends(rate_limit)) -> dict:
    """Answers that disagree with the organisation's own policy documents, with the conflicting sentences."""
    return contradictions.for_tenant(principal.tenant_id)
