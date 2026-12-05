"""Search and cited question answering over a tenant's documents."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.auth import Principal
from app.ratelimit import rate_limit
from app.services import knowledge, llm

router = APIRouter(tags=["search"], dependencies=[Depends(rate_limit)])


class SearchRequest(BaseModel):
    query: str = Field(min_length=2, max_length=1000)
    k: int = Field(default=5, ge=1, le=20)
    mode: Literal["bm25", "dense", "hybrid", "hybrid_rerank"] | None = None


class AskRequest(BaseModel):
    question: str = Field(min_length=2, max_length=1000)
    k: int = Field(default=3, ge=1, le=10)


@router.post("/search")
async def search(request: SearchRequest, principal: Principal = Depends(rate_limit)) -> dict:
    mode = request.mode or knowledge.default_mode()
    hits = knowledge.search(principal.tenant_id, request.query, k=request.k, mode=mode)
    return {"query": request.query, "mode": mode, "results": [h.to_dict() for h in hits]}


@router.post("/ask")
async def ask(request: AskRequest, principal: Principal = Depends(rate_limit)) -> dict:
    """Answer from the organisation's documents, citing the passages used.

    Uses the local LLM when it is available; otherwise returns the best passages
    verbatim (extractive mode), so every statement is still traceable.
    """
    hits = knowledge.search(principal.tenant_id, request.question, k=request.k)
    citations = [h.chunk.citation() for h in hits]
    if not hits:
        return {"answer": "No relevant passages were found in your documents.", "mode": "none", "citations": []}
    try:
        answer = llm.get_rag_response(request.question, knowledge.sources_for_llm(hits))
        mode = "llm"
    except llm.LLMUnavailable:
        answer = " ".join(f"[{i}] {h.chunk.text}" for i, h in enumerate(hits, start=1))
        mode = "extractive"
    return {"answer": answer, "mode": mode, "citations": citations}
