"""Risk in money and likelihood (feature 8)."""

from __future__ import annotations

import csv
import io

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.auth import Principal
from app.config import get_settings
from app.ratelimit import rate_limit
from app.services import controls, uploads
from app.services.risk import fair, vulns

router = APIRouter(prefix="/risk", tags=["risk"], dependencies=[Depends(rate_limit)])
MAX_FINDINGS = 5000


class ScenarioIn(BaseModel):
    id: str = Field(max_length=64)
    name: str = Field(max_length=200)
    tef: tuple[float, float, float]
    vulnerability: tuple[float, float, float]
    controls: dict[str, float] = Field(default_factory=dict)
    primary_loss: tuple[float, float, float]
    secondary_loss: tuple[float, float, float] = (0.0, 0.0, 0.0)
    secondary_probability: float = Field(default=0.0, ge=0, le=1)


class AssessmentRequest(BaseModel):
    scenarios: list[ScenarioIn] | None = Field(default=None, max_length=50)
    simulations: int = Field(default=10_000, ge=1_000, le=100_000)


class FindingIn(BaseModel):
    cve: str = Field(max_length=32)
    asset: str = Field(default="", max_length=200)
    cvss: float | None = Field(default=None, ge=0, le=10)


class FindingsRequest(BaseModel):
    findings: list[FindingIn] = Field(max_length=MAX_FINDINGS)


def _validate(s: ScenarioIn) -> fair.Scenario:
    for name in ("tef", "vulnerability", "primary_loss", "secondary_loss"):
        low, mode, high = getattr(s, name)
        if not 0 <= low <= mode <= high:
            raise HTTPException(status_code=422, detail=f"{s.id}.{name} must satisfy 0 <= min <= most likely <= max")
    if s.vulnerability[2] > 1 or any(not 0 <= e <= 1 for e in s.controls.values()):
        raise HTTPException(status_code=422, detail=f"{s.id}: probabilities and effectiveness must be within 0-1")
    unknown = set(s.controls) - {c["id"] for c in controls.controls()}
    if unknown:
        raise HTTPException(status_code=422, detail=f"{s.id}: unknown controls {sorted(unknown)}")
    return fair.Scenario.from_dict(s.model_dump())


def _labels(tenant_id: str) -> dict[str, str]:
    return {cid: r["label"] for cid, r in controls.latest_responses(tenant_id).items()}


@router.post("/assessment")
async def assessment(request: AssessmentRequest, principal: Principal = Depends(rate_limit)) -> dict:
    """Expected annual loss (FAIR Monte Carlo) from the organisation's answers, and the fixes that cut it most.

    Without ``scenarios`` the illustrative defaults are used; send your own calibrated ranges for real figures.
    """
    scenarios = tuple(_validate(s) for s in request.scenarios) if request.scenarios else None
    result = fair.assess(_labels(principal.tenant_id), scenarios=scenarios, n=request.simulations)
    return {**result, "calibrated": scenarios is not None}


@router.get("/scenarios")
async def scenarios() -> dict:
    return {"scenarios": [s.__dict__ for s in fair.default_scenarios()], "note": "Illustrative defaults; calibrate."}


@router.post("/findings")
async def findings(request: FindingsRequest) -> dict:
    """Rank CVE findings: CISA KEV first, then EPSS exploitation probability, then CVSS."""
    try:
        return vulns.prioritise([f.model_dump() for f in request.findings])
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/findings/upload")
async def findings_upload(file: UploadFile = File(...)) -> dict:
    """The same from a scanner CSV export with columns ``cve`` and optionally ``asset`` and ``cvss``."""
    _, _, content = await uploads.read_validated(file, allowed=uploads.CSV_ONLY)
    rows = list(csv.DictReader(io.StringIO(content.decode("utf-8-sig"))))
    if len(rows) > MAX_FINDINGS:
        raise HTTPException(status_code=422, detail=f"At most {MAX_FINDINGS} findings per upload")
    items = [{k.strip().lower(): (v or "").strip() for k, v in r.items() if k} for r in rows]
    try:
        return vulns.prioritise([i for i in items if i.get("cve")])
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/intel")
async def intel_status() -> dict:
    return vulns.status()


@router.post("/intel/refresh")
async def intel_refresh() -> dict:
    """Download the current CISA KEV catalogue and FIRST EPSS scores (when ENABLE_INTEL_REFRESH is set)."""
    if not get_settings().enable_intel_refresh:
        raise HTTPException(
            status_code=403, detail="Feed refresh is disabled; an operator runs scripts/refresh_threat_intel.py"
        )
    try:
        return vulns.refresh()
    except OSError as exc:
        raise HTTPException(status_code=502, detail="Could not download threat intelligence feeds") from exc
