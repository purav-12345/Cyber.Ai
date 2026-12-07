"""Control library, framework coverage and readiness per framework."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from app.auth import Principal
from app.ratelimit import rate_limit
from app.services import controls

router = APIRouter(tags=["controls"], dependencies=[Depends(rate_limit)])


@router.get("/frameworks")
async def list_frameworks() -> dict:
    return {"frameworks": controls.framework_summaries()}


@router.get("/controls")
async def list_controls(framework: str | None = Query(default=None, max_length=32)) -> dict:
    try:
        items = controls.controls(framework)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Unknown framework") from exc
    return {"controls": items}


@router.get("/readiness")
async def readiness(detail: bool = False, principal: Principal = Depends(rate_limit)) -> dict:
    """Compliance readiness per framework from the organisation's latest graded answers."""
    return {"frameworks": controls.readiness(principal.tenant_id, detail=detail)}
