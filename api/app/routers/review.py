"""Human review and explanations (feature 17)."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from app.auth import Principal
from app.ratelimit import rate_limit
from app.services import review, shadow

router = APIRouter(prefix="/review", tags=["review"], dependencies=[Depends(rate_limit)])


class Decision(BaseModel):
    decision: str = Field(pattern="^(accepted|overridden)$")
    label: str | None = None
    comment: str | None = Field(default=None, max_length=2000)


@router.get("")
def queue(evidence: bool = True, principal: Principal = Depends(rate_limit)) -> list[dict]:
    """Every current grade with its reasoning and evidence, low-confidence unreviewed grades first."""
    return review.explanations(principal.tenant_id, evidence=evidence)


@router.post("/{control_id}")
async def decide(control_id: str, body: Decision, principal: Principal = Depends(rate_limit)) -> dict:
    try:
        return review.decide(
            principal.tenant_id, principal.user_id, control_id, body.decision, body.label, body.comment
        )
    except review.NotFound as exc:
        raise HTTPException(status_code=404, detail=f"no answer for {exc}") from exc
    except review.Conflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/labelled.jsonl")
async def labelled(principal: Principal = Depends(rate_limit)) -> Response:
    """Review decisions in the evaluation answers format (eval/data/answers/*.jsonl)."""
    rows = review.labelled_examples(principal.tenant_id)
    return Response(
        content="".join(json.dumps(r) + "\n" for r in rows),
        media_type="application/x-ndjson",
        headers={"Content-Disposition": 'attachment; filename="cyberai-reviewed-answers.jsonl"'},
    )


@router.get("/metrics")
async def metrics(principal: Principal = Depends(rate_limit)) -> dict:
    return review.metrics(principal.tenant_id)


@router.get("/shadow")
async def shadow_comparison(principal: Principal = Depends(rate_limit)) -> dict:
    """Production grader vs the shadow challenger (feature 30): agreement and accuracy on reviewed answers."""
    return shadow.report(principal.tenant_id)
