"""Per-tenant document knowledge base: index uploads, search them, cite sources."""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass

import numpy as np
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import defer

from app.config import get_settings
from app.db import session_scope
from app.models import Chunk as ChunkRow
from app.models import Document, DocumentRedaction, IndexVersion
from app.services import crypto, redaction, vector_store
from app.services.parsing import ParsedDocument
from app.services.retrieval import Chunk, HybridIndex, SearchHit, chunk_text

_lock = threading.Lock()
_indexes: dict[str, tuple[int, HybridIndex]] = {}  # tenant_id -> (index version, index over its documents)


@dataclass
class IndexedDocument:
    id: str
    filename: str
    chunks: int
    pages: int | None
    characters: int
    parser: str
    redactions: dict[str, int] | None = None


def _dense_enabled() -> bool:
    return get_settings().enable_dense


def default_mode() -> str:
    settings = get_settings()
    if not settings.enable_dense:
        return "bm25"
    return "hybrid_rerank" if settings.enable_rerank else "hybrid"


def add_document(
    tenant_id: str, document_id: str, filename: str, extension: str, size: int, parsed: ParsedDocument
) -> IndexedDocument:
    # Personal data and secrets are replaced before chunking, so search, embeddings, chat and evidence
    # quotes only ever see placeholders. Page offsets are moved to match the redacted text.
    red = redaction.redact(parsed.text)
    page_starts = [red.map_offset(p) for p in parsed.page_starts] if parsed.page_starts else parsed.page_starts
    parsed = ParsedDocument(red.text, page_starts, parsed.parser)
    chunks = chunk_text(parsed.text, document_id, parsed.page_starts, meta={"filename": filename})
    index = HybridIndex(chunks, dense=_dense_enabled())
    pgvector = index.has_dense and vector_store.enabled()
    if pgvector:
        vector_store.ensure_schema()  # before the transaction: its DDL must not wait on this upload's locks
    with session_scope() as session:
        session.add(
            Document(
                id=document_id,
                tenant_id=tenant_id,
                filename=filename,
                extension=extension,
                size_bytes=size,
                pages=parsed.pages,
                characters=len(parsed.text),
                parser=parsed.parser,
            )
        )
        session.add(
            DocumentRedaction(document_id=document_id, tenant_id=tenant_id, counts_json=json.dumps(red.counts()))
        )
        session.flush()
        for i, c in enumerate(chunks):
            vector = index.embeddings[i].astype(np.float32).tobytes() if index.has_dense else None
            session.add(
                ChunkRow(
                    id=c.id,
                    document_id=document_id,
                    tenant_id=tenant_id,
                    ordinal=i,
                    text_encrypted=crypto.encrypt(c.text.encode()),
                    start=c.start,
                    end=c.end,
                    page=c.page,
                    section_encrypted=crypto.encrypt(c.section.encode()),
                    embedding=vector,
                )
            )
        if pgvector:
            session.flush()
            vector_store.add(session, tenant_id, [c.id for c in chunks], index.embeddings)
        _bump(session, tenant_id)
    invalidate(tenant_id)
    return IndexedDocument(
        document_id, filename, len(chunks), parsed.pages, len(parsed.text), parsed.parser, red.counts()
    )


def list_documents(tenant_id: str) -> list[dict]:
    with session_scope() as session:
        rows = session.scalars(
            select(Document).where(Document.tenant_id == tenant_id).order_by(Document.created_at.desc())
        ).all()
        counts = {
            r.document_id: json.loads(r.counts_json)
            for r in session.scalars(select(DocumentRedaction).where(DocumentRedaction.tenant_id == tenant_id))
        }
        return [
            {
                "id": d.id,
                "filename": d.filename,
                "pages": d.pages,
                "characters": d.characters,
                "parser": d.parser,
                "redactions": counts.get(d.id, {}),
                "created_at": d.created_at.isoformat(),
            }
            for d in rows
        ]


def delete_document(tenant_id: str, document_id: str) -> bool:
    with session_scope() as session:
        doc = session.get(Document, document_id)
        if doc is None or doc.tenant_id != tenant_id:
            return False
        session.execute(delete(ChunkRow).where(ChunkRow.document_id == document_id))
        session.execute(delete(DocumentRedaction).where(DocumentRedaction.document_id == document_id))
        session.delete(doc)
        _bump(session, tenant_id)
    invalidate(tenant_id)
    return True


def _load_index(tenant_id: str) -> HybridIndex:
    pgvector = _dense_enabled() and vector_store.enabled()
    query = (
        select(ChunkRow, Document.filename)
        .join(Document, Document.id == ChunkRow.document_id)
        .where(ChunkRow.tenant_id == tenant_id)
        .order_by(ChunkRow.document_id, ChunkRow.ordinal)
    )
    if pgvector:
        query = query.options(defer(ChunkRow.embedding))  # vectors stay in Postgres
    with session_scope() as session:
        rows = session.execute(query).all()
    chunks = [
        Chunk(
            id=r.id,
            doc_id=r.document_id,
            text=crypto.decrypt(r.text_encrypted).decode(),
            start=r.start,
            end=r.end,
            section=crypto.decrypt(r.section_encrypted).decode(),
            page=r.page,
            meta={"filename": filename},
        )
        for r, filename in rows
    ]
    if pgvector:
        position = {c.id: i for i, c in enumerate(chunks)}

        def dense_search(q: np.ndarray) -> list[tuple[int, float]]:
            return [(position[c], s) for c, s in vector_store.nearest(tenant_id, q) if c in position]

        return HybridIndex(chunks, dense=True, dense_search=dense_search)
    vectors = [r.embedding for r, _ in rows]
    embeddings = None
    if chunks and all(v is not None for v in vectors):
        embeddings = np.vstack([np.frombuffer(v, dtype=np.float32) for v in vectors])
    return HybridIndex(chunks, embeddings=embeddings, dense=_dense_enabled())


def _bump(session, tenant_id: str) -> None:
    """Advance the tenant's index version in the same transaction as the change to its chunks."""
    if session.execute(
        update(IndexVersion).where(IndexVersion.tenant_id == tenant_id).values(version=IndexVersion.version + 1)
    ).rowcount:
        return
    try:
        with session.begin_nested():  # first change for this tenant; another instance may insert it too
            session.add(IndexVersion(tenant_id=tenant_id, version=1))
    except IntegrityError:
        session.execute(
            update(IndexVersion).where(IndexVersion.tenant_id == tenant_id).values(version=IndexVersion.version + 1)
        )


def _version(tenant_id: str) -> int:
    with session_scope() as session:
        v = session.scalar(select(IndexVersion.version).where(IndexVersion.tenant_id == tenant_id))
    return v or 0


def get_index(tenant_id: str) -> HybridIndex:
    """The tenant's index, reloaded when another instance (or this one) changed its documents.

    The version is read before the chunks, so a cached index is never newer than its version says:
    a change committed in between only causes one extra reload.
    """
    version = _version(tenant_id)
    with _lock:
        cached = _indexes.get(tenant_id)
    if cached is not None and cached[0] == version:
        return cached[1]
    index = _load_index(tenant_id)
    with _lock:
        _indexes[tenant_id] = (version, index)
    return index


def invalidate(tenant_id: str) -> None:
    with _lock:
        _indexes.pop(tenant_id, None)


def reset() -> None:
    with _lock:
        _indexes.clear()


def search(tenant_id: str, query: str, k: int = 5, mode: str | None = None) -> list[SearchHit]:
    return get_index(tenant_id).search(query, k=k, mode=mode or default_mode())


def sources_for_llm(hits: list[SearchHit]) -> list[dict]:
    """Shape hits like llmware query results so they can be passed to the prompt model."""
    return [
        {
            "text": h.chunk.text,
            "file_source": h.chunk.meta.get("filename", h.chunk.doc_id),
            "page_num": h.chunk.page or 0,
            "rerank_score": h.score,
        }
        for h in hits
    ]
