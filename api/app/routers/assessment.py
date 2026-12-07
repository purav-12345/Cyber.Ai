"""Questionnaire endpoints."""

from __future__ import annotations

import csv

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth import Principal
from app.config import get_settings
from app.ratelimit import rate_limit
from app.services import adaptive, contradictions, controls, coverage, grading, knowledge, llm, shadow, uploads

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


@router.get("/assessment/next")
async def next_question(principal: Principal = Depends(rate_limit)) -> dict:
    """Adaptive assessment: the most informative question to ask next, or ``done``.

    Uses the organisation's answers so far (including accepted prefill drafts).
    Domains the uploaded policies barely cover (feature 6) count double, so
    questions go where the risk is. Stops when every domain's readiness is
    known to within ``ADAPTIVE_MAX_STD``; unanswered controls are estimated.
    """
    responses = controls.latest_responses(principal.tenant_id)
    answers = {cid: r["label"] for cid, r in responses.items()}
    chunks = knowledge.get_index(principal.tenant_id).chunks
    gaps = {c.domain for c in coverage.analyse_chunks(chunks, "keyword") if c.is_gap} if chunks else set()
    weights = {d: 2.0 for d in gaps}
    plan = adaptive.plan(answers, max_std=get_settings().adaptive_max_std, weights=weights)
    estimated = {cid: {"label": e["label"]} for cid, e in plan.control_estimates.items()}
    question = None
    if plan.next_control:
        c = controls.control(plan.next_control)
        question = {"id": c["id"], "domain": c["domain"], "question": c["question"]}
    return {
        **plan.to_dict(),
        "question": question,
        "total_controls": len(controls.controls()),
        "priority_domains": sorted(gaps),
        "estimated_readiness": [
            {"framework": r["framework"], "name": r["name"], "readiness": r["readiness"]}
            for r in controls.readiness(principal.tenant_id, responses={**estimated, **responses})
        ],
    }


@router.post("/answer")
async def process_answer(request: AnswerRequest, principal: Principal = Depends(rate_limit)) -> dict:
    """Grade an answer (label, maturity 0-5) and ask a follow-up when the control is not fully in place."""
    hits = knowledge.search(principal.tenant_id, request.question, k=3)
    context = "\n\n".join(h.chunk.text for h in hits) or None
    result = grading.grade(request.question, request.answer, context=context)
    if request.control_id:
        try:
            response_id = controls.record_response(
                principal.tenant_id, request.control_id, request.answer, result, author=principal.user_id
            )
        except controls.UnknownControl as exc:
            raise HTTPException(status_code=404, detail="Unknown control") from exc
        shadow.submit(response_id, request.question, request.answer, context, result)
    body = {"grade": result.to_dict(), "evidence": [h.chunk.citation() for h in hits]}
    if request.control_id and result.label != "unknown":
        control = controls.control(request.control_id)
        policy_hits = knowledge.search(principal.tenant_id, control["question"], k=3)
        finding = contradictions.check_hits(control, request.answer, result.label, policy_hits)
        body["policy_conflict"] = finding.to_dict() if finding.flagged else None
    if not result.needs_follow_up:
        return {**body, "message": "Positive response received"}
    if result.follow_up:  # written by the fine-tuned grader (feature 24)
        return {**body, "follow_up_question": result.follow_up}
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
