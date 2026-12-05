"""Knowledge graph of controls, ATT&CK techniques, threat groups and D3FEND (feature 7)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.auth import Principal
from app.ratelimit import rate_limit
from app.services import controls, graph

router = APIRouter(prefix="/graph", tags=["graph"], dependencies=[Depends(rate_limit)])


class GraphQuestion(BaseModel):
    question: str = Field(min_length=3, max_length=500)


def _labels(tenant_id: str) -> dict[str, str]:
    return {cid: r["label"] for cid, r in controls.latest_responses(tenant_id).items()}


@router.get("/stats")
async def stats() -> dict:
    """Graph size and how much of ATT&CK the control library can mitigate."""
    graph.ensure_synced()
    return {**graph.load().stats(), "backend": graph.backend()}


@router.get("/exposure")
async def exposure(limit: int = Query(default=50, ge=1, le=500), principal: Principal = Depends(rate_limit)) -> dict:
    """ATT&CK techniques left open by the organisation's missing controls, most-used first.

    Computed with Cypher in Neo4j when it is configured, otherwise in memory.
    """
    labels = _labels(principal.tenant_id)
    g = graph.load()
    result = g.exposure(labels, limit=limit)
    from_neo4j = graph.exposed_via_neo4j(labels) if graph.neo4j_driver() else None
    if from_neo4j is not None:
        result["exposed"] = [g.technique_info(r["id"], g.paths(r["id"], labels)) for r in from_neo4j[:limit]]
        result["counts"]["exposed"] = len(from_neo4j)
    return {**result, "backend": graph.backend()}


@router.get("/controls/{control_id}/impact")
async def impact(control_id: str) -> dict:
    """What an attacker gains if this control is missing (all other controls assumed in place)."""
    try:
        return graph.load().impact_of_missing(control_id)
    except controls.UnknownControl as exc:
        raise HTTPException(status_code=404, detail="Unknown control") from exc


@router.post("/ask")
async def ask(request: GraphQuestion, principal: Principal = Depends(rate_limit)) -> dict:
    """Questions such as "what breaks if MFA is missing?" or "how is T1078 mitigated?", answered from the graph."""
    return graph.load().ask(request.question, _labels(principal.tenant_id))
