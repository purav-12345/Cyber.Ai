"""Questionnaire endpoints."""

from __future__ import annotations

import csv

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.config import get_settings
from app.data.questions import sorted_questions
from app.services import llm
from app.state import store

router = APIRouter(tags=["assessment"])

NEGATIVE_ANSWERS = {"no", "not", "none", "never", "nope", "negative"}


class AnswerRequest(BaseModel):
    question: str
    answer: str


class SaveResultsRequest(BaseModel):
    results: dict[str, str]


@router.get("/questions")
async def get_questions() -> dict:
    return {"questions": sorted_questions()}


@router.post("/answer")
async def process_answer(request: AnswerRequest) -> dict:
    if request.answer.strip().lower() in NEGATIVE_ANSWERS:
        reason = f"{request.question} received a negative response."
        try:
            follow_up = llm.generate_follow_up_question(reason, store.parser_output or [])
        except llm.LLMUnavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return {"follow_up_question": follow_up}
    return {"message": "Positive response received"}


@router.post("/save_results")
async def save_results(request: SaveResultsRequest) -> dict:
    path = get_settings().data_dir / "questions_answers.csv"
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["Question", "Answer"])
        writer.writerows(request.results.items())
    return {"message": f"Results saved to {path.name}"}
