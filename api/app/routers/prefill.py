"""Draft questionnaire answers from uploaded policies; the user confirms them."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth import Principal
from app.ratelimit import rate_limit
from app.services import controls, prefill
from app.services.grading import Grade

router = APIRouter(tags=["prefill"], dependencies=[Depends(rate_limit)])


class AcceptedDraft(BaseModel):
    control_id: str = Field(max_length=32)
    label: Literal["yes", "partial", "no", "unknown"]
    maturity: int | None = Field(default=None, ge=0, le=5)
    evidence: str = Field(default="", max_length=2000)


class AcceptRequest(BaseModel):
    drafts: list[AcceptedDraft] = Field(max_length=500)


@router.post("/prefill")
async def draft_answers(principal: Principal = Depends(rate_limit)) -> dict:
    """Draft an answer for every control from the organisation's documents, with citations."""
    drafts = prefill.draft_for_tenant(principal.tenant_id)
    return {"summary": prefill.summary(drafts), "drafts": [d.to_dict() for d in drafts]}


@router.post("/prefill/accept")
async def accept_drafts(request: AcceptRequest, principal: Principal = Depends(rate_limit)) -> dict:
    """Store confirmed drafts as the organisation's answers (they then count towards readiness)."""
    for item in request.drafts:
        grade = Grade(item.label, item.maturity, 1.0, method="prefill", cues=["confirmed by user"])
        answer = f"Confirmed from policy documents. Evidence: {item.evidence}".strip()
        try:
            controls.record_response(principal.tenant_id, item.control_id, answer, grade, author=principal.user_id)
        except controls.UnknownControl as exc:
            raise HTTPException(status_code=404, detail=f"Unknown control {item.control_id}") from exc
    return {"accepted": len(request.drafts)}
