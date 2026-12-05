"""Generate missing policies and tabletop exercises (feature 11)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.auth import Principal
from app.ratelimit import rate_limit
from app.services import controls, coverage, generation, knowledge
from app.services.retrieval.models import ModelUnavailable

router = APIRouter(prefix="/generate", tags=["generation"], dependencies=[Depends(rate_limit)])
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class Details(BaseModel):
    org_name: str = Field(default="the Organisation", max_length=120)
    industry: str = Field(default="", max_length=80)
    framework: str = Field(default="iso_27001_2022", pattern="^(iso_27001_2022|nist_csf_2_0|cis_v8|soc2)$")
    security_owner: str = Field(default="the Information Security Lead", max_length=120)
    it_owner: str = Field(default="the IT Manager", max_length=120)
    hr_owner: str = Field(default="HR", max_length=120)
    engineering_owner: str = Field(default="the Head of Engineering", max_length=120)
    privacy_owner: str = Field(default="the Data Protection Officer", max_length=120)
    bc_owner: str = Field(default="the Operations Manager", max_length=120)
    facilities_owner: str = Field(default="the Facilities Manager", max_length=120)
    ir_team: str = Field(
        default="the Information Security Lead, the IT Manager and a member of senior management", max_length=200
    )
    report_contact: str = Field(default="the IT service desk", max_length=120)
    effective_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")

    def org(self) -> generation.OrgDetails:
        values = self.model_dump(exclude_none=True)
        return generation.OrgDetails(**values)


class PolicyRequest(BaseModel):
    domain: str
    details: Details = Field(default_factory=Details)


class TabletopRequest(BaseModel):
    details: Details = Field(default_factory=Details)


class Review(BaseModel):
    rating: int = Field(ge=1, le=5)
    hours_to_draft: float | None = Field(
        default=None, ge=0, le=1000, description="Hours it would take to write by hand"
    )


def _labels(tenant_id: str) -> dict[str, str]:
    return {cid: r["label"] for cid, r in controls.latest_responses(tenant_id).items()}


def _respond(doc: dict, fmt: str, filename: str) -> Response | dict:
    if fmt == "markdown":
        return Response(
            doc["markdown"],
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}.md"'},
        )
    if fmt == "docx":
        return Response(
            generation.to_docx(doc["markdown"]),
            media_type=DOCX,
            headers={"Content-Disposition": f'attachment; filename="{filename}.docx"'},
        )
    return doc


@router.get("/policies")
async def policies(principal: Principal = Depends(rate_limit)) -> dict:
    """Which domains lack a policy (coverage gaps in the uploaded documents) and the templates available."""
    chunks = knowledge.get_index(principal.tenant_id).chunks
    if chunks:
        try:
            missing = sorted(c.domain for c in coverage.analyse_chunks(chunks, coverage.default_method()) if c.is_gap)
        except ModelUnavailable:
            missing = sorted(c.domain for c in coverage.analyse_chunks(chunks, "keyword") if c.is_gap)
    else:
        missing = [d["id"] for d in controls.library()["domains"]]
    return {
        "documents_uploaded": bool(chunks),
        "missing": missing,
        "templates": generation.template_coverage(),
    }


@router.post("/policy")
async def generate_policy(
    request: PolicyRequest,
    format: str = Query(default="json", pattern="^(json|markdown|docx)$"),
    principal: Principal = Depends(rate_limit),
):
    """Draft a policy for one domain from Cyber.AI's templates and the organisation's details."""
    try:
        doc = generation.policy(request.domain, request.details.org(), _labels(principal.tenant_id))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"No template for domain {request.domain!r}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    doc["document_id"] = generation.record(principal.tenant_id, "policy", request.domain, doc["words"])
    return _respond(doc, format, f"{request.domain}-policy")


@router.post("/tabletop")
async def generate_tabletop(
    request: TabletopRequest,
    format: str = Query(default="json", pattern="^(json|markdown|docx)$"),
    principal: Principal = Depends(rate_limit),
):
    """A tabletop exercise built from the ATT&CK techniques the organisation is most exposed to."""
    try:
        doc = generation.tabletop(request.details.org(), _labels(principal.tenant_id))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    doc["document_id"] = generation.record(principal.tenant_id, "tabletop", None, doc["words"])
    return _respond(doc, format, "tabletop-exercise")


@router.post("/documents/{document_id}/review")
async def review_document(document_id: int, review: Review, principal: Principal = Depends(rate_limit)) -> dict:
    """Record a reviewer's rating (1-5) and how long the document would have taken to write by hand."""
    try:
        generation.review(principal.tenant_id, document_id, review.rating, review.hours_to_draft)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Unknown document") from exc
    return {"reviewed": document_id}


@router.get("/metrics")
async def metrics(principal: Principal = Depends(rate_limit)) -> dict:
    return generation.metrics(principal.tenant_id)
