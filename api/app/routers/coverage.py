"""Domain coverage heat map over the organisation's uploaded policies (feature 6)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from app.auth import Principal
from app.ratelimit import rate_limit
from app.services import coverage, knowledge
from app.services.retrieval.models import ModelUnavailable

router = APIRouter(tags=["coverage"], dependencies=[Depends(rate_limit)])


@router.get("/coverage")
async def domain_coverage(
    method: str | None = Query(default=None, description="keyword, semantic, semantic_graded or hybrid"),
    principal: Principal = Depends(rate_limit),
) -> dict:
    """How well the uploaded documents cover each security domain, and which domains are gaps."""
    method = method or coverage.default_method()
    if method not in coverage.METHODS:
        raise HTTPException(status_code=422, detail=f"method must be one of {', '.join(coverage.METHODS)}")
    chunks = knowledge.get_index(principal.tenant_id).chunks
    if not chunks:
        raise HTTPException(status_code=404, detail="Upload a policy document first")
    try:
        result = coverage.analyse_chunks(chunks, method)
    except ModelUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    domains = [{**c.to_dict(), "strength": coverage.strength(c, method)} for c in result]
    return {
        "method": method,
        "documents": len({c.doc_id for c in chunks}),
        "gaps": [d["domain"] for d in domains if d["is_gap"]],
        "domains": domains,
    }
