"""Dense vectors in Postgres with pgvector (feature 31, ``VECTOR_STORE=pgvector``).

By default each API instance holds every tenant's chunk embeddings in memory (``VECTOR_STORE=memory``),
loaded from the database on first search. With pgvector, the vectors live in one shared table and each
search asks Postgres for the tenant's nearest chunks, so instances no longer hold (or load) the vectors:
memory per instance no longer grows with the corpus and a new instance answers its first search without
reading every embedding. BM25 and the reranker are unchanged.

Search is exact (a scan of the tenant's rows, using the tenant index), not approximate, so results match
the in-memory search up to the fusion of chunks outside the top ``DENSE_CANDIDATES`` (see retrieval.index).
"""

from __future__ import annotations

from functools import lru_cache

import numpy as np
from sqlalchemy import text

from app.config import get_settings
from app.db import get_engine, session_scope

DENSE_CANDIDATES = 200


class VectorStoreError(RuntimeError):
    pass


def enabled() -> bool:
    settings = get_settings()
    if settings.vector_store != "pgvector":
        return False
    if not settings.sqlalchemy_url.startswith("postgresql"):
        raise VectorStoreError("VECTOR_STORE=pgvector needs DATABASE_URL to point at PostgreSQL")
    return True


@lru_cache(maxsize=1)
def ensure_schema() -> bool:
    with get_engine().begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS chunk_vectors ("
                " chunk_id VARCHAR(64) PRIMARY KEY REFERENCES chunks(id) ON DELETE CASCADE,"
                " tenant_id VARCHAR(128) NOT NULL,"
                " embedding vector NOT NULL)"
            )
        )
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_chunk_vectors_tenant ON chunk_vectors (tenant_id)"))
    return True


def _literal(v: np.ndarray) -> str:
    return "[" + ",".join(f"{float(x):.7g}" for x in v) + "]"


def add(session, tenant_id: str, chunk_ids: list[str], embeddings: np.ndarray) -> None:
    """Store a document's chunk vectors in the same transaction as its chunks (call ensure_schema first)."""
    session.execute(
        text(
            "INSERT INTO chunk_vectors (chunk_id, tenant_id, embedding) VALUES (:c, :t, CAST(:e AS vector))"
            " ON CONFLICT (chunk_id) DO UPDATE SET embedding = EXCLUDED.embedding"
        ),
        [{"c": c, "t": tenant_id, "e": _literal(e)} for c, e in zip(chunk_ids, embeddings, strict=True)],
    )


def nearest(tenant_id: str, query: np.ndarray, n: int = DENSE_CANDIDATES) -> list[tuple[str, float]]:
    """The tenant's ``n`` chunks with the highest inner product with ``query`` (vectors are normalised)."""
    ensure_schema()
    with session_scope() as session:
        rows = session.execute(
            text(
                "SELECT chunk_id, -(embedding <#> CAST(:q AS vector)) AS score FROM chunk_vectors"
                " WHERE tenant_id = :t ORDER BY embedding <#> CAST(:q AS vector) LIMIT :n"
            ),
            {"q": _literal(query), "t": tenant_id, "n": n},
        ).all()
    return [(r[0], float(r[1])) for r in rows]


def reset() -> None:
    ensure_schema.cache_clear()
