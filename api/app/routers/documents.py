"""Document upload, summarisation and vulnerability extraction."""

from __future__ import annotations

import io
import os

from fastapi import APIRouter, File, HTTPException, UploadFile

from app.config import get_settings
from app.services import llm, securebert
from app.services import text_analysis as ta
from app.state import store

router = APIRouter(tags=["documents"])


@router.post("/upload")
async def upload_file(file: UploadFile = File(...)) -> dict:
    folder = get_settings().data_dir / "uploads"
    folder.mkdir(parents=True, exist_ok=True)
    file_path = os.path.join(folder, file.filename)
    with open(file_path, "wb") as buffer:
        buffer.write(await file.read())
    try:
        store.parser_output = llm.parse_file(folder, file.filename)
    except llm.LLMUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"message": f"Document Parsed and Ready - {len(store.parser_output)} chunks"}


@router.post("/summarize")
async def summarize(file: UploadFile = File(...)) -> dict:
    folder = get_settings().data_dir / "tmp"
    folder.mkdir(parents=True, exist_ok=True)
    file_path = os.path.join(folder, file.filename)
    with open(file_path, "wb") as buffer:
        buffer.write(await file.read())
    try:
        return {"summary": llm.summarize_document(folder, file.filename)}
    except llm.LLMUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"An error occurred: {exc}") from exc
    finally:
        if os.path.exists(file_path):
            os.remove(file_path)


@router.post("/vulnerabilities/")
async def extract_vulnerabilities(pdf: UploadFile = File(...)) -> dict:
    """Extract candidate vulnerability terms from a PDF."""
    try:
        doc_text = ta.extract_text_from_pdf(io.BytesIO(await pdf.read()))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not read PDF: {exc}") from exc
    vulnerabilities, top_candidates = securebert.analyse(doc_text, ta.SECURITY_TERMS_CORPUS)
    return {"vulnerabilities": vulnerabilities, "top_candidates": top_candidates}
