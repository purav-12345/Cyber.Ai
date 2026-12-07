"""Collaboration: team roles, question owners, due dates and reminders (feature 18)."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth import Principal
from app.ratelimit import rate_limit
from app.services import team

router = APIRouter(prefix="/team", tags=["team"], dependencies=[Depends(rate_limit)])


class Join(BaseModel):
    name: str | None = Field(default=None, max_length=120)


class Role(BaseModel):
    role: str


class Assign(BaseModel):
    assignee: str = Field(max_length=128)
    control_ids: list[str] | None = Field(default=None, max_length=48)
    domain: str | None = Field(default=None, max_length=64)
    due: date | None = None
    note: str | None = Field(default=None, max_length=500)


def _errors(fn):
    try:
        return fn()
    except team.Forbidden as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except team.NotFound as exc:
        raise HTTPException(status_code=404, detail=f"{exc} is not a member of this workspace") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/join")
async def join(body: Join, principal: Principal = Depends(rate_limit)) -> dict:
    """Register the caller in the organisation's workspace (the first member becomes owner)."""
    return team.join(principal.tenant_id, principal.user_id, body.name)


@router.get("/members")
async def members(principal: Principal = Depends(rate_limit)) -> list[dict]:
    return team.members(principal.tenant_id)


@router.put("/members/{user_id}")
async def set_role(user_id: str, body: Role, principal: Principal = Depends(rate_limit)) -> dict:
    return _errors(lambda: team.set_role(principal.tenant_id, principal.user_id, user_id, body.role))


@router.post("/assignments")
async def assign(body: Assign, principal: Principal = Depends(rate_limit)) -> list[dict]:
    return _errors(
        lambda: team.assign(
            principal.tenant_id,
            principal.user_id,
            body.assignee,
            body.control_ids,
            body.domain,
            body.due,
            body.note,
        )
    )


@router.get("/assignments")
async def assignments(mine: bool = False, principal: Principal = Depends(rate_limit)) -> list[dict]:
    return team.assignments(principal.tenant_id, assignee=principal.user_id if mine else None)


@router.get("/reminders")
async def reminders(principal: Principal = Depends(rate_limit)) -> list[dict]:
    return team.reminders(principal.tenant_id, principal.user_id)


@router.get("/metrics")
async def metrics(principal: Principal = Depends(rate_limit)) -> dict:
    return team.metrics(principal.tenant_id)
