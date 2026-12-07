"""Verify answers against live system configuration (feature 12)."""

from __future__ import annotations

import re
import time

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.auth import Principal
from app.config import get_settings
from app.ratelimit import rate_limit
from app.services import controls, verification
from app.services.uploads import UploadTooLarge, read_limited

router = APIRouter(prefix="/verification", tags=["verification"], dependencies=[Depends(rate_limit)])
REGION = re.compile(r"^[a-z]{2}(-gov)?-[a-z]+-\d$")


class AwsScan(BaseModel):
    role_arn: str | None = Field(
        default=None, pattern=r"^arn:aws(-us-gov|-cn)?:iam::\d{12}:role/[\w+=,.@/-]+$", max_length=2048
    )
    external_id: str | None = Field(default=None, min_length=2, max_length=1224, pattern=r"^[\w+=,.@:/-]+$")
    regions: list[str] = Field(default_factory=lambda: ["us-east-1"], min_length=1, max_length=20)


def _labels(tenant_id: str) -> dict[str, str]:
    return {cid: r["label"] for cid, r in controls.latest_responses(tenant_id).items()}


@router.get("/mapping")
async def mapping_info() -> dict:
    """Which Prowler checks map to which controls, and the built-in AWS checks."""
    return verification.mapping_info()


@router.post("/prowler")
async def upload_prowler(file: UploadFile = File(...), principal: Principal = Depends(rate_limit)) -> dict:
    """Compare a Prowler report (OCSF JSON or CSV) with the organisation's answers. The report is not stored."""
    started = time.perf_counter()
    try:
        raw = read_limited(file.file, get_settings().max_upload_bytes)
    except UploadTooLarge as exc:
        raise HTTPException(status_code=413, detail=f"File exceeds {get_settings().max_upload_mb} MB") from exc
    try:
        results = verification.parse_report(raw)
    except verification.ReportError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return verification.verify(principal.tenant_id, "prowler", results, _labels(principal.tenant_id), started)


@router.post("/aws")
async def scan_aws(body: AwsScan, principal: Principal = Depends(rate_limit)) -> dict:
    """Run the built-in read-only AWS checks with the server's credentials (optionally assuming a role)."""
    if not get_settings().enable_aws_verification:
        raise HTTPException(status_code=403, detail="AWS verification is disabled (set ENABLE_AWS_VERIFICATION=true)")
    if any(not REGION.match(r) for r in body.regions):
        raise HTTPException(status_code=422, detail="invalid region name")
    started = time.perf_counter()
    try:
        session = verification.aws_session(body.role_arn, body.external_id, body.regions[0])
        results = verification.scan_aws(session, list(dict.fromkeys(body.regions)))
    except ImportError as exc:
        raise HTTPException(status_code=503, detail="boto3 is not installed") from exc
    except Exception as exc:  # botocore ClientError / NoCredentialsError
        code = getattr(exc, "response", {}).get("Error", {}).get("Code") or type(exc).__name__
        raise HTTPException(status_code=502, detail=f"AWS scan failed: {code}") from exc
    return verification.verify(principal.tenant_id, "aws", results, _labels(principal.tenant_id), started)


@router.get("/latest")
async def latest(principal: Principal = Depends(rate_limit)) -> dict:
    run = verification.latest(principal.tenant_id)
    if run is None:
        raise HTTPException(status_code=404, detail="no verification run yet")
    return run


@router.get("/metrics")
async def metrics(principal: Principal = Depends(rate_limit)) -> dict:
    return verification.metrics(principal.tenant_id)
