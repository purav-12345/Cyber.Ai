"""Document upload, summarisation and vulnerability extraction."""

from __future__ import annotations

import io
import logging

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from app import state
from app.auth import Principal
from app.ratelimit import rate_limit
from app.services import llm, securebert, uploads
from app.services import text_analysis as ta

router = APIRouter(tags=["documents"], dependencies=[Depends(rate_limit)])
logger = logging.getLogger(__name__)


@router.post("/upload")
async def upload_file(file: UploadFile = File(...), principal: Principal = Depends(rate_limit)) -> dict:
    name, extension, content = await uploads.read_validated(file)
    stored = uploads.store(principal, name, extension, content)
    try:
        with uploads.plaintext_copy(stored) as (folder, filename):
            chunks = llm.parse_file(folder, filename)
    except llm.LLMUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Parsing failed for upload %s", stored.id)
        raise HTTPException(status_code=422, detail="The document could not be parsed") from exc
    state.set_parser_output(principal.tenant_id, chunks)
    return {"message": f"Document Parsed and Ready - {len(chunks)} chunks", "document_id": stored.id}


@router.post("/summarize")
async def summarize(file: UploadFile = File(...), principal: Principal = Depends(rate_limit)) -> dict:
    name, extension, content = await uploads.read_validated(file)
    stored = uploads.store(principal, name, extension, content)
    try:
        with uploads.plaintext_copy(stored) as (folder, filename):
            return {"summary": llm.summarize_document(folder, filename)}
    except llm.LLMUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Summarisation failed for upload %s", stored.id)
        raise HTTPException(status_code=500, detail="Summarisation failed") from exc
    finally:
        stored.path.unlink(missing_ok=True)


@router.post("/vulnerabilities/")
async def extract_vulnerabilities(pdf: UploadFile = File(...)) -> dict:
    """Extract candidate vulnerability terms from a PDF."""
    _, _, content = await uploads.read_validated(pdf, allowed=uploads.PDF_ONLY)
    try:
        doc_text = ta.extract_text_from_pdf(io.BytesIO(content))
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Could not read PDF") from exc
    vulnerabilities, top_candidates = securebert.analyse(doc_text, ta.SECURITY_TERMS_CORPUS)
    return {"vulnerabilities": vulnerabilities, "top_candidates": top_candidates}
