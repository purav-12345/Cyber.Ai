"""Document upload, listing, summarisation and vulnerability extraction."""

from __future__ import annotations

import io
import logging
import shutil
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile

from app.auth import Principal
from app.config import get_settings
from app.ratelimit import rate_limit
from app.services import jobs, knowledge, llm, parsing, redaction, securebert, uploads
from app.services import text_analysis as ta

router = APIRouter(tags=["documents"], dependencies=[Depends(rate_limit)])
logger = logging.getLogger(__name__)


@router.post("/upload")
async def upload_file(
    response: Response,
    file: UploadFile = File(...),
    background: bool = False,
    principal: Principal = Depends(rate_limit),
) -> dict:
    """Store (encrypted), parse and index a document for search and question answering.

    With ``background=true`` the call returns at once (202) with a job to poll at
    ``GET /jobs/{id}``; use it for large or scanned documents.
    """
    name, extension, content = await uploads.read_validated(file)
    stored = uploads.store(principal, name, extension, content)
    if background and not get_settings().sync_uploads:
        response.status_code = 202
        return {"job": jobs.submit(principal.tenant_id, stored, name, extension, content)}
    try:
        parsed = parsing.parse(content, extension)
    except parsing.ParseError as exc:
        stored.path.unlink(missing_ok=True)
        jobs.record(principal.tenant_id, name, extension, "failed", message=str(exc))
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    doc = knowledge.add_document(principal.tenant_id, stored.id, name, extension, len(content), parsed)
    jobs.record(principal.tenant_id, name, extension, "done", document_id=doc.id, parser=doc.parser)
    return {
        "message": f"Document Parsed and Ready - {doc.chunks} chunks",
        "document_id": doc.id,
        "chunks": doc.chunks,
        "pages": doc.pages,
        "parser": doc.parser,
        "redactions": doc.redactions,
    }


@router.get("/documents")
async def list_documents(principal: Principal = Depends(rate_limit)) -> dict:
    return {"documents": knowledge.list_documents(principal.tenant_id)}


@router.delete("/documents/{document_id}")
async def delete_document(document_id: str, principal: Principal = Depends(rate_limit)) -> dict:
    if not knowledge.delete_document(principal.tenant_id, document_id):
        raise HTTPException(status_code=404, detail="Document not found")
    for path in uploads.tenant_dir(principal, "uploads").glob(f"{document_id}*"):
        path.unlink(missing_ok=True)
    return {"deleted": document_id}


@router.post("/summarize")
async def summarize(file: UploadFile = File(...), principal: Principal = Depends(rate_limit)) -> dict:
    """Summarise a document. The model sees its text with personal data and secrets redacted."""
    _, extension, content = await uploads.read_validated(file)
    try:
        parsed = parsing.parse(content, extension)
    except parsing.ParseError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    folder = Path(tempfile.mkdtemp(prefix="cyberai-"))
    try:
        (folder / "document.txt").write_text(redaction.redact_text(parsed.text))
        return {"summary": llm.summarize_document(folder, "document.txt")}
    except llm.LLMUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Summarisation failed for tenant %s", principal.tenant_id)
        raise HTTPException(status_code=500, detail="Summarisation failed") from exc
    finally:
        shutil.rmtree(folder, ignore_errors=True)


@router.post("/vulnerabilities/")
async def extract_vulnerabilities(pdf: UploadFile = File(...)) -> dict:
    """Extract candidate vulnerability terms from a PDF."""
    _, _, content = await uploads.read_validated(pdf, allowed=uploads.PDF_ONLY)
    try:
        doc_text = ta.extract_text_from_pdf(io.BytesIO(content))
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Could not read PDF") from exc
    doc_text = redaction.redact_text(doc_text)
    vulnerabilities, top_candidates = securebert.analyse(doc_text, ta.SECURITY_TERMS_CORPUS)
    return {"vulnerabilities": vulnerabilities, "top_candidates": top_candidates}


@router.get("/jobs")
async def list_jobs(principal: Principal = Depends(rate_limit)) -> list[dict]:
    return jobs.list_jobs(principal.tenant_id)


@router.get("/jobs/metrics")
async def job_metrics(principal: Principal = Depends(rate_limit)) -> dict:
    """Share of documents parsed successfully, per file type."""
    return jobs.metrics(principal.tenant_id)


@router.get("/jobs/{job_id}")
async def get_job(job_id: str, principal: Principal = Depends(rate_limit)) -> dict:
    job = jobs.get(principal.tenant_id, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Unknown job")
    return job
