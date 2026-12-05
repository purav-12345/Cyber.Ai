"""Questionnaire endpoints."""

from __future__ import annotations

import csv

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth import Principal
from app.ratelimit import rate_limit
from app.services import controls, grading, knowledge, llm, uploads

router = APIRouter(tags=["assessment"], dependencies=[Depends(rate_limit)])

FALLBACK_FOLLOW_UPS = {
    "no": "You indicated this is not in place. Is there a compensating control, and is there a plan "
    "with an owner and a target date to address it?",
    "partial": "Which systems, teams or locations are not yet covered, and what would it take to extend "
    "it to all of them?",
    "unknown": "Who in your organisation would know the answer? Could you confirm with them and update this response?",
}
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


class AnswerRequest(BaseModel):
    question: str = Field(max_length=2000)
    answer: str = Field(max_length=10000)
    control_id: str | None = Field(default=None, max_length=32, description="Store the graded answer for this control")


class SaveResultsRequest(BaseModel):
    results: dict[str, str] = Field(max_length=500)


def csv_safe(value: str) -> str:
    """Neutralise spreadsheet formula injection (OWASP CSV injection)."""
    return f"'{value}" if value.startswith(_FORMULA_PREFIXES) else value


@router.get("/questions")
async def get_questions() -> dict:
    """The questionnaire: one question per control in the library, grouped by domain."""
    titles = {d["id"]: d["title"] for d in controls.library()["domains"]}
    return {
        "questions": [
            {"id": c["id"], "topic": titles[c["domain"]], "domain": c["domain"], "question": c["question"]}
            for c in controls.controls()
        ]
    }


@router.post("/answer")
async def process_answer(request: AnswerRequest, principal: Principal = Depends(rate_limit)) -> dict:
    """Grade an answer (label, maturity 0-5) and ask a follow-up when the control is not fully in place."""
    hits = knowledge.search(principal.tenant_id, request.question, k=3)
    context = "\n\n".join(h.chunk.text for h in hits) or None
    result = grading.grade(request.question, request.answer, context=context)
    if request.control_id:
        try:
            controls.record_response(principal.tenant_id, request.control_id, request.answer, result)
        except controls.UnknownControl as exc:
            raise HTTPException(status_code=404, detail="Unknown control") from exc
    body = {"grade": result.to_dict(), "evidence": [h.chunk.citation() for h in hits]}
    if not result.needs_follow_up:
        return {**body, "message": "Positive response received"}
    reason = f"{request.question} was answered '{request.answer[:300]}', graded {result.label}."
    try:
        follow_up = llm.generate_follow_up_question(reason, knowledge.sources_for_llm(hits))
    except llm.LLMUnavailable:
        follow_up = FALLBACK_FOLLOW_UPS[result.label]
    return {**body, "follow_up_question": follow_up}


@router.post("/save_results")
async def save_results(request: SaveResultsRequest, principal: Principal = Depends(rate_limit)) -> dict:
    path = uploads.tenant_dir(principal) / "questions_answers.csv"
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["Question", "Answer"])
        writer.writerows((csv_safe(q), csv_safe(a)) for q, a in request.results.items())
    return {"message": f"Results saved to {path.name}"}
