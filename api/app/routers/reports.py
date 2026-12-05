"""Executive and technical reports (feature 15)."""

from __future__ import annotations

import re
import time

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field

from app.auth import Principal
from app.ratelimit import rate_limit
from app.services import reports

router = APIRouter(prefix="/reports", tags=["reports"], dependencies=[Depends(rate_limit)])


class Rating(BaseModel):
    score: int = Field(ge=0, le=10)


def _org(name: str) -> str:
    return re.sub(r"[^\w .,&'()-]", "", name).strip()[:100] or "Your organisation"


@router.get("/summary")
def summary(
    organisation: str = Query("Your organisation", max_length=200),
    evidence: bool = False,
    principal: Principal = Depends(rate_limit),
) -> dict:
    """The report content as JSON (the evidence appendix is left out unless asked for)."""
    return reports.build(principal.tenant_id, _org(organisation), evidence=evidence)


@router.get("/download/{fmt}")
def download(
    fmt: str,
    organisation: str = Query("Your organisation", max_length=200),
    principal: Principal = Depends(rate_limit),
) -> Response:
    if fmt not in reports.RENDERERS:
        raise HTTPException(status_code=404, detail=f"format must be one of {sorted(reports.RENDERERS)}")
    started = time.perf_counter()
    report = reports.build(principal.tenant_id, _org(organisation))
    data, info = reports.render(report, fmt)
    seconds = time.perf_counter() - started
    reports.record(principal.tenant_id, fmt, seconds, info)
    filename = f"cyberai-assessment-{report['generated_at'][:10]}.{fmt}"
    return Response(
        content=data,
        media_type=reports.MEDIA[fmt],
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "X-Generation-Seconds": f"{seconds:.3f}"},
    )


@router.post("/feedback")
async def feedback(body: Rating, principal: Principal = Depends(rate_limit)) -> dict:
    reports.feedback(principal.tenant_id, body.score)
    return {"ok": True}


@router.get("/metrics")
async def metrics(principal: Principal = Depends(rate_limit)) -> dict:
    return reports.metrics(principal.tenant_id)
