"""Third-party (vendor) risk assessments (feature 14)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.auth import Principal
from app.config import get_settings
from app.ratelimit import rate_limit, rate_limit_anonymous
from app.services import vendors
from app.services.uploads import UploadTooLarge, read_limited

router = APIRouter(prefix="/vendors", tags=["vendors"], dependencies=[Depends(rate_limit)])
portal = APIRouter(prefix="/vendor-portal", tags=["vendor portal"], dependencies=[Depends(rate_limit_anonymous)])
TOKEN = r"^[A-Za-z0-9_-]{20,64}$"  # nosec B105 - a pattern for link tokens, not a password


class NewVendor(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    criticality: str = Field(default="medium", pattern="^(low|medium|high)$")
    contact: str | None = Field(default=None, max_length=200)


class Send(BaseModel):
    questionnaire: str = Field(default="lite", pattern="^(lite|full)$")
    days: int = Field(default=vendors.LINK_DAYS, ge=1, le=90)


class Review(BaseModel):
    label: str = Field(pattern="^(yes|partial|no|unknown)$")


class Answers(BaseModel):
    answers: dict[str, str] = Field(max_length=200)


def _not_found(exc: Exception) -> HTTPException:
    return HTTPException(status_code=404, detail="not found")


@router.get("")
async def list_vendors(principal: Principal = Depends(rate_limit)) -> list[dict]:
    return vendors.list_vendors(principal.tenant_id)


@router.post("")
async def create_vendor(body: NewVendor, principal: Principal = Depends(rate_limit)) -> dict:
    return vendors.create_vendor(principal.tenant_id, body.name, body.criticality, body.contact)


@router.get("/metrics")
async def metrics(principal: Principal = Depends(rate_limit)) -> dict:
    return vendors.metrics(principal.tenant_id)


@router.get("/questionnaires/{kind}")
async def questionnaire(kind: str) -> list[dict]:
    try:
        return vendors.questionnaire(kind)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{vendor_id}")
async def vendor(vendor_id: int, principal: Principal = Depends(rate_limit)) -> dict:
    try:
        return vendors.vendor_detail(principal.tenant_id, vendor_id)
    except vendors.NotFound as exc:
        raise _not_found(exc) from exc


@router.post("/{vendor_id}/assessments")
async def send(vendor_id: int, body: Send, principal: Principal = Depends(rate_limit)) -> dict:
    """Create a questionnaire link for the vendor. The token is shown once; share the link with the vendor."""
    try:
        return vendors.send(principal.tenant_id, vendor_id, body.questionnaire, body.days)
    except vendors.NotFound as exc:
        raise _not_found(exc) from exc


@router.post("/{vendor_id}/import")
async def import_questionnaire(
    vendor_id: int, file: UploadFile = File(...), principal: Principal = Depends(rate_limit)
) -> dict:
    """Grade the vendor's own completed questionnaire (SIG, CAIQ or similar; CSV or XLSX with question and answer
    columns)."""
    try:
        raw = read_limited(file.file, get_settings().max_upload_bytes)
    except UploadTooLarge as exc:
        raise HTTPException(status_code=413, detail=f"File exceeds {get_settings().max_upload_mb} MB") from exc
    try:
        return vendors.import_responses(principal.tenant_id, vendor_id, raw, file.filename or "")
    except vendors.NotFound as exc:
        raise _not_found(exc) from exc
    except Exception as exc:  # unreadable spreadsheet
        raise HTTPException(status_code=422, detail=f"could not read the questionnaire: {exc}") from exc


@router.post("/assessments/{assessment_id}/answers/{control_id}/review")
async def review(assessment_id: int, control_id: str, body: Review, principal: Principal = Depends(rate_limit)) -> dict:
    try:
        vendors.review(principal.tenant_id, assessment_id, control_id, body.label)
    except vendors.NotFound as exc:
        raise _not_found(exc) from exc
    return {"ok": True}


@router.post("/assessments/{assessment_id}/revoke")
async def revoke(assessment_id: int, principal: Principal = Depends(rate_limit)) -> dict:
    try:
        vendors.revoke(principal.tenant_id, assessment_id)
    except vendors.NotFound as exc:
        raise _not_found(exc) from exc
    return {"ok": True}


def _check(token: str) -> None:
    import re

    if not re.match(TOKEN, token):
        raise HTTPException(status_code=404, detail="link is invalid or has expired")


@portal.get("/{token}")
async def open_link(token: str) -> dict:
    """The vendor's view of the questionnaire (no account needed)."""
    _check(token)
    try:
        return vendors.portal(token)
    except vendors.LinkInvalid as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@portal.put("/{token}/draft")
async def save_draft(token: str, body: Answers) -> dict:
    _check(token)
    try:
        vendors.save_draft(token, body.answers)
    except vendors.LinkInvalid as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"saved": True}


@portal.post("/{token}/submit")
async def submit(token: str, body: Answers) -> dict:
    _check(token)
    try:
        return vendors.submit(token, body.answers)
    except vendors.LinkInvalid as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
