"""Prioritised remediation plan, what-if simulator and ticket export (feature 9)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.auth import Principal
from app.ratelimit import rate_limit
from app.services import controls, plan

router = APIRouter(prefix="/plan", tags=["plan"], dependencies=[Depends(rate_limit)])


class PlanRequest(BaseModel):
    effort_overrides: dict[str, float] = Field(default_factory=dict, description="control id -> hours")
    rank_by: str = Field(default="balanced", pattern="^(balanced|score|risk)$")


class SimulateRequest(PlanRequest):
    completed: list[str] = Field(default_factory=list, max_length=200)


class ExportItem(BaseModel):
    control_id: str
    reference: str | None = Field(default=None, max_length=500)


class ExportRecord(BaseModel):
    target: str = Field(pattern="^(github|jira)$")
    items: list[ExportItem] = Field(max_length=200)


def _labels(tenant_id: str) -> dict[str, str]:
    return {cid: r["label"] for cid, r in controls.latest_responses(tenant_id).items()}


def _check_overrides(overrides: dict[str, float]) -> None:
    if any(not 0 < h <= 10_000 for h in overrides.values()):
        raise HTTPException(status_code=422, detail="Effort overrides must be between 0 and 10,000 hours")


def _plan(principal: Principal, overrides: dict[str, float], rank_by: str = "balanced") -> dict:
    _check_overrides(overrides)
    try:
        return plan.build(_labels(principal.tenant_id), overrides, rank_by=rank_by)
    except controls.UnknownControl as exc:
        raise HTTPException(status_code=422, detail=f"Unknown control: {exc.args[0]}") from exc


@router.get("")
async def get_plan(
    rank_by: str = Query(default="balanced", pattern="^(balanced|score|risk)$"),
    principal: Principal = Depends(rate_limit),
) -> dict:
    """Every open action scored for score gain, loss reduction, techniques closed and effort, best value first."""
    return _plan(principal, {}, rank_by)


@router.post("")
async def post_plan(request: PlanRequest, principal: Principal = Depends(rate_limit)) -> dict:
    """The same with your own effort estimates (hours per control)."""
    return _plan(principal, request.effort_overrides, request.rank_by)


@router.post("/simulate")
async def simulate(request: SimulateRequest, principal: Principal = Depends(rate_limit)) -> dict:
    """What if these actions were done? Projected score, framework readiness, expected loss and exposure."""
    _check_overrides(request.effort_overrides)
    try:
        return plan.simulate(_labels(principal.tenant_id), request.completed, request.effort_overrides)
    except controls.UnknownControl as exc:
        raise HTTPException(status_code=422, detail=f"Unknown control: {exc.args[0]}") from exc


def _selected(principal: Principal, ids: str | None) -> list[dict]:
    actions = plan.build(_labels(principal.tenant_id))["actions"]
    if ids:
        wanted = {i.strip().upper() for i in ids.split(",") if i.strip()}
        unknown = wanted - {a["control_id"] for a in actions}
        if unknown:
            raise HTTPException(status_code=422, detail=f"Not open actions: {', '.join(sorted(unknown))}")
        actions = [a for a in actions if a["control_id"] in wanted]
    return actions


@router.get("/issues")
async def issues(
    controls_param: str | None = Query(default=None, alias="controls"), principal: Principal = Depends(rate_limit)
) -> dict:
    """Ticket title, body and labels per action, ready for the GitHub issues API.

    The browser creates the issues with the user's own GitHub token (it never reaches this server)
    and then reports them with ``POST /plan/exports``.
    """
    return {"issues": [{"control_id": a["control_id"], **plan.issue(a)} for a in _selected(principal, controls_param)]}


@router.get("/export/jira.csv")
async def jira_export(
    controls_param: str | None = Query(default=None, alias="controls"), principal: Principal = Depends(rate_limit)
) -> Response:
    """Actions as a CSV for Jira's CSV import."""
    actions = _selected(principal, controls_param)
    plan.record_exports(principal.tenant_id, [(a["control_id"], None) for a in actions], "jira-csv")
    return Response(
        plan.jira_csv(actions),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="cyberai-remediation-plan.csv"'},
    )


@router.post("/exports")
async def record_exports(request: ExportRecord, principal: Principal = Depends(rate_limit)) -> dict:
    """Record tickets created outside the API (e.g. GitHub issues created from the browser)."""
    try:
        n = plan.record_exports(
            principal.tenant_id, [(i.control_id, i.reference) for i in request.items], request.target
        )
    except controls.UnknownControl as exc:
        raise HTTPException(status_code=422, detail=f"Unknown control: {exc.args[0]}") from exc
    return {"recorded": n}


@router.get("/metrics")
async def metrics(principal: Principal = Depends(rate_limit)) -> dict:
    return plan.metrics(principal.tenant_id, _labels(principal.tenant_id))
