"""Assessment history, trends and industry benchmarks (feature 16)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.auth import Principal
from app.ratelimit import rate_limit
from app.services import history

router = APIRouter(prefix="/history", tags=["history"], dependencies=[Depends(rate_limit)])


class Profile(BaseModel):
    industry: str
    size: str
    share_benchmark: bool = True


@router.get("")
async def get_history(principal: Principal = Depends(rate_limit)) -> dict:
    return history.history(principal.tenant_id)


@router.post("/snapshots")
def save(principal: Principal = Depends(rate_limit)) -> dict:
    try:
        return history.save_snapshot(principal.tenant_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/profile")
async def get_profile(principal: Principal = Depends(rate_limit)) -> dict:
    return {**history.get_profile(principal.tenant_id), "industries": history.INDUSTRIES, "sizes": history.SIZES}


@router.put("/profile")
async def put_profile(body: Profile, principal: Principal = Depends(rate_limit)) -> dict:
    try:
        return history.set_profile(principal.tenant_id, body.industry, body.size, body.share_benchmark)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/benchmark")
async def benchmark(principal: Principal = Depends(rate_limit)) -> dict:
    return history.benchmark(principal.tenant_id)


@router.get("/metrics")
async def metrics(principal: Principal = Depends(rate_limit)) -> dict:
    return history.metrics(principal.tenant_id)
