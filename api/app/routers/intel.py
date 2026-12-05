"""Threat intelligence tailored to the organisation's technology stack (feature 13)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.auth import Principal
from app.config import get_settings
from app.ratelimit import rate_limit
from app.services import intel

router = APIRouter(prefix="/intel", tags=["threat intelligence"], dependencies=[Depends(rate_limit)])


class StackEntry(BaseModel):
    product_id: str = Field(max_length=64)
    version: str | None = Field(default=None, max_length=32, pattern=r"^[\w.\- ]+$")
    source: str = Field(default="manual", pattern="^(document|manual)$")


class Stack(BaseModel):
    items: list[StackEntry] = Field(max_length=200)


class Mark(BaseModel):
    relevant: bool


@router.get("/catalog")
async def catalog() -> list[dict]:
    """Products Cyber.AI can recognise and match to feeds."""
    return [{"product_id": p.id, "name": p.name, "category": p.category} for p in intel.catalog().values()]


@router.get("/stack")
async def get_stack(principal: Principal = Depends(rate_limit)) -> list[dict]:
    return intel.get_stack(principal.tenant_id)


@router.get("/stack/detect")
async def detect_stack(principal: Principal = Depends(rate_limit)) -> list[dict]:
    """Products named in the uploaded documents, with the sentences they appear in. Nothing is saved."""
    return intel.detect(principal.tenant_id)


@router.put("/stack")
async def set_stack(body: Stack, principal: Principal = Depends(rate_limit)) -> list[dict]:
    try:
        return intel.set_stack(principal.tenant_id, [i.model_dump() for i in body.items])
    except KeyError as exc:
        raise HTTPException(status_code=422, detail=f"unknown product: {exc.args[0]}") from exc


@router.get("/feed")
async def feed(
    days: int = Query(default=30, ge=1, le=365),
    min_cvss: float | None = Query(default=None, ge=0, le=10),
    principal: Principal = Depends(rate_limit),
) -> dict:
    """KEV entries, CVEs and vendor advisories affecting the organisation's stack."""
    return intel.feed(principal.tenant_id, days=days, min_cvss=min_cvss)


@router.post("/alerts/{alert_id}/relevance")
async def mark(alert_id: int, body: Mark, principal: Principal = Depends(rate_limit)) -> dict:
    try:
        intel.mark(principal.tenant_id, alert_id, body.relevant)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="alert not found") from exc
    return {"ok": True}


@router.get("/metrics")
async def metrics(principal: Principal = Depends(rate_limit)) -> dict:
    return intel.metrics(principal.tenant_id)


@router.post("/refresh")
async def refresh(principal: Principal = Depends(rate_limit)) -> dict:
    """Download KEV, recent NVD CVEs and the configured advisory feeds (disabled unless ENABLE_INTEL_REFRESH)."""
    settings = get_settings()
    if not settings.enable_intel_refresh:
        raise HTTPException(status_code=403, detail="Feed refresh is disabled (set ENABLE_INTEL_REFRESH=true)")
    from app.services.risk import vulns

    try:
        vulns.refresh()
        intel.refresh_nvd(days=7, api_key=settings.nvd_api_key)
        intel.refresh_advisories(list(settings.intel_advisory_feeds))
    except Exception as exc:  # network errors
        raise HTTPException(status_code=502, detail=f"feed refresh failed: {type(exc).__name__}") from exc
    return intel.feed_status()
