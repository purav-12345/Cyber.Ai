"""Chunking, BM25, hybrid fusion, parsing and the search/ask endpoints."""

from __future__ import annotations

import io
import os

import numpy as np
import pytest

from app.services import knowledge, llm, parsing
from app.services.retrieval import HybridIndex, chunk_text, models
from app.services.retrieval.bm25 import BM25, tokenize

POLICY = """# Information Security Policy

## 1. Purpose
This policy sets out how the organisation protects its information.

## 2. Access Control
All remote access requires multi-factor authentication.
Privileged accounts are reviewed every quarter by the system owner.

- Shared accounts are prohibited.
- Accounts are disabled within 24 hours of termination.

## 3. Backup and Recovery
Backups of production data are taken nightly and restore tests are performed every month.
"""


def test_chunks_follow_structure_and_keep_offsets():
    chunks = chunk_text(POLICY, "doc1")
    assert chunks, "no chunks produced"
    for c in chunks:
        assert POLICY[c.start : c.end].strip() == c.text.strip()
    mfa = next(c for c in chunks if "multi-factor" in c.text)
    assert mfa.section.endswith("2. Access Control")
    bullets = [c for c in chunks if "Shared accounts" in c.text]
    assert len(bullets) == 1 and "Backups" not in bullets[0].text


def test_wrapped_bullets_stay_whole():
    # PDF text and wrapped Markdown break list items across lines; each item must stay one chunk.
    text = (
        "## Authentication\n\n"
        "- Multi-factor authentication is required for all remote access, email, cloud consoles and\n"
        "  every administrator and privileged account.\n"
        "- Shared and generic accounts are prohibited, and service credentials are kept in a vault.\n"
    )
    chunks = chunk_text(text, "d")
    mfa = next(c for c in chunks if "Multi-factor" in c.text)
    assert "every administrator and privileged account." in mfa.text
    assert "Shared" not in mfa.text
    assert text[mfa.start : mfa.end] == mfa.text


def test_short_blocks_do_not_merge_across_headings():
    text = (
        "## Continuity\n\n- There is no business continuity plan.\n\n"
        "## Physical Security\n\n- The server room door is controlled by a key card and access is logged.\n"
    )
    chunks = chunk_text(text, "d")
    bcp = next(c for c in chunks if "continuity plan" in c.text)
    assert "Physical" not in bcp.text and "key card" not in bcp.text
    assert bcp.section.endswith("Continuity")
    door = next(c for c in chunks if "key card" in c.text)
    assert door.section.endswith("Physical Security")


def test_chunks_record_page_numbers():
    text = "Page one text about passwords and their length.\n\nPage two text about firewalls and segmentation."
    chunks = chunk_text(text, "d", page_starts=[0, text.index("Page two")])
    assert [c.page for c in chunks] == [1, 2]


def test_long_blocks_are_split_at_sentences():
    long_text = " ".join(f"Sentence number {i} explains a security requirement in detail." for i in range(60))
    chunks = chunk_text(long_text, "d")
    assert len(chunks) > 1
    assert all(len(c.text) <= 1000 for c in chunks)
    assert all(c.text.rstrip().endswith(".") for c in chunks)


def test_tokenizer_stems_plurals():
    assert tokenize("Backups are restored") == tokenize("backup is restore") or "backup" in tokenize("Backups")


def test_bm25_prefers_matching_chunk():
    bm25 = BM25(["firewall rules block inbound traffic", "passwords must be twelve characters"])
    scores = bm25.scores("firewall")
    assert scores[0] > 0 and scores[1] == 0


def test_bm25_search_returns_only_matches():
    index = HybridIndex(chunk_text(POLICY, "doc1"), dense=False)
    hits = index.search("restore tests", k=5, mode="bm25")
    assert hits and "restore tests" in hits[0].chunk.text
    assert index.search("zebra", mode="bm25") == []


def test_dense_mode_falls_back_to_bm25_without_embeddings():
    index = HybridIndex(chunk_text(POLICY, "doc1"), dense=False)
    assert index.search("multi-factor", mode="hybrid_rerank")[0].scores.keys() == {"bm25"}


def test_hybrid_fusion_and_rerank_with_stub_models(monkeypatch):
    chunks = chunk_text(POLICY, "doc1")
    texts = [c.text for c in chunks]
    # Fake embeddings: the backup chunk is the "semantic" match for the query.
    target = next(i for i, t in enumerate(texts) if "Backups" in t)
    emb = np.eye(len(chunks), dtype=np.float32)
    monkeypatch.setattr(models, "embed_query", lambda q: emb[target])
    monkeypatch.setattr(models, "rerank", lambda q, ts: [10.0 if "Backups" in t else 0.0 for t in ts])
    index = HybridIndex(chunks, embeddings=emb)
    # No keyword overlap with the backup chunk, yet dense + RRF finds it.
    hybrid = index.search("how do we recover lost data", mode="hybrid")
    assert hybrid[0].chunk.text == texts[target]
    assert "rrf" in hybrid[0].scores
    reranked = index.search("multi-factor", mode="hybrid_rerank")
    assert "Backups" in reranked[0].chunk.text and "rerank" in reranked[0].scores


def test_rerank_failure_keeps_fused_order(monkeypatch):
    chunks = chunk_text(POLICY, "doc1")
    emb = np.eye(len(chunks), dtype=np.float32)
    monkeypatch.setattr(models, "embed_query", lambda q: emb[0])

    def broken(q, ts):
        raise models.ModelUnavailable("offline")

    monkeypatch.setattr(models, "rerank", broken)
    hits = HybridIndex(chunks, embeddings=emb).search("policy", mode="hybrid_rerank")
    assert hits and "rerank" not in hits[0].scores


def test_unknown_mode_rejected():
    with pytest.raises(ValueError):
        HybridIndex(chunk_text(POLICY, "d"), dense=False).search("x", mode="magic")


def test_parse_text_and_pdf(pdf_bytes):
    assert parsing.parse(b"plain text policy", ".txt").text == "plain text policy"
    parsed = parsing.parse(pdf_bytes("Passwords are rotated."), ".pdf")
    assert "Passwords are rotated." in parsed.text and parsed.pages == 1 and parsed.parser == "pypdf"


def test_parse_docx_keeps_headings_and_tables():
    docx = pytest.importorskip("docx")
    document = docx.Document()
    document.add_heading("Access Control", level=1)
    document.add_paragraph("MFA is required for all users.")
    table = document.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "System"
    table.rows[0].cells[1].text = "Owner"
    buf = io.BytesIO()
    document.save(buf)
    parsed = parsing.parse(buf.getvalue(), ".docx")
    assert "# Access Control" in parsed.text
    assert "System | Owner" in parsed.text
    assert chunk_text(parsed.text, "d")[0].section == "Access Control"


def test_parse_rejects_empty_document(pdf_bytes):
    with pytest.raises(parsing.ParseError):
        parsing.parse(b"   ", ".txt")


# --- endpoints ----------------------------------------------------------------


def _upload(client, pdf_bytes, text, name="policy.pdf"):
    r = client.post("/upload", files={"file": (name, pdf_bytes(text), "application/pdf")})
    assert r.status_code == 200, r.text
    return r.json()


def test_upload_list_search_delete(client, pdf_bytes):
    body = _upload(client, pdf_bytes, "Backups are taken nightly and restore tests run every month.")
    assert body["chunks"] == 1 and body["pages"] == 1
    docs = client.get("/documents").json()["documents"]
    assert [d["id"] for d in docs] == [body["document_id"]]

    r = client.post("/search", json={"query": "how often are restore tests", "k": 3})
    result = r.json()
    assert result["mode"] == "bm25"
    citation = result["results"][0]["citation"]
    assert citation["document"] == "policy.pdf" and citation["page"] == 1
    assert "restore tests" in citation["quote"]

    assert client.delete(f"/documents/{body['document_id']}").status_code == 200
    assert client.get("/documents").json()["documents"] == []
    assert client.post("/search", json={"query": "restore"}).json()["results"] == []
    assert client.delete(f"/documents/{body['document_id']}").status_code == 404


def test_index_survives_cache_reset(client, pdf_bytes):
    _upload(client, pdf_bytes, "Firewall rules deny inbound traffic by default.")
    knowledge.reset()  # e.g. a restart: the index is rebuilt from the database
    assert client.post("/search", json={"query": "firewall"}).json()["results"]


def test_changes_made_through_another_instance_are_seen(client, monkeypatch, pdf_bytes):
    """Feature 31: each instance caches its index; another instance's upload or delete must not leave it stale."""
    first = _upload(client, pdf_bytes, "Firewall rules deny inbound traffic by default.")
    assert client.post("/search", json={"query": "firewall"}).json()["results"]  # this instance caches the index
    # Another instance changes the same tenant's documents: it cannot invalidate this process's cache.
    monkeypatch.setattr(knowledge, "invalidate", lambda tenant_id: None)
    _upload(client, pdf_bytes, "Backups are encrypted and restore tests run every month.", name="backup.pdf")
    hits = client.post("/search", json={"query": "restore tests backups"}).json()["results"]
    assert hits and hits[0]["citation"]["document"] == "backup.pdf"
    assert client.delete(f"/documents/{first['document_id']}").status_code == 200
    assert client.post("/search", json={"query": "firewall inbound"}).json()["results"] == []


def test_ask_extractive_without_llm(client, monkeypatch, pdf_bytes):
    monkeypatch.setenv("ENABLE_LLM", "0")
    from app.config import get_settings

    get_settings.cache_clear()
    _upload(client, pdf_bytes, "Multi-factor authentication is required for remote access.")
    r = client.post("/ask", json={"question": "Is multi-factor authentication required?"}).json()
    assert r["mode"] == "extractive"
    assert "[1]" in r["answer"] and r["citations"][0]["document"] == "policy.pdf"


def test_ask_uses_llm_with_cited_sources(client, monkeypatch, pdf_bytes):
    captured = {}

    def fake_rag(prompt, sources):
        captured["sources"] = sources
        return "Yes, MFA is required."

    monkeypatch.setattr(llm, "get_rag_response", fake_rag)
    _upload(client, pdf_bytes, "Multi-factor authentication is required for remote access.")
    r = client.post("/ask", json={"question": "Is multi-factor authentication required?"}).json()
    assert r == {**r, "answer": "Yes, MFA is required.", "mode": "llm"}
    assert captured["sources"][0]["file_source"] == "policy.pdf"


def test_ask_with_no_documents(client):
    assert client.post("/ask", json={"question": "anything at all?"}).json()["mode"] == "none"


def test_unparseable_upload_is_rejected_and_not_kept(client):
    from app.config import get_settings

    r = client.post("/upload", files={"file": ("empty.pdf", b"%PDF-1.4\n%%EOF", "application/pdf")})
    assert r.status_code == 422
    assert not [p for p in get_settings().data_dir.rglob("*") if p.is_file() and "uploads" in p.parts]


def test_search_validates_input(client):
    assert client.post("/search", json={"query": "x"}).status_code == 422
    assert client.post("/search", json={"query": "valid", "mode": "magic"}).status_code == 422
    assert client.post("/search", json={"query": "valid", "k": 500}).status_code == 422


def test_running_headers_and_tabs_are_removed():
    topics = ["passwords", "backups", "firewalls", "incidents"]
    pages = [
        f"Acme Security Policy\tPage {n} of 4\nRules\tabout\t{topic} apply to everyone.\nMore on {topic}.\nConfidential"
        for n, topic in enumerate(topics, start=1)
    ]
    parsed = parsing._join_pages(pages, "pypdf")
    assert "Page 2 of 4" not in parsed.text and "Confidential" not in parsed.text
    assert "Rules about firewalls apply to everyone." in parsed.text
    assert parsed.pages == 4


def _keyword_vectors(texts):
    """Deterministic stand-in embeddings: one dimension per topic, normalised."""
    topics = ("backup restore recover data", "firewall inbound traffic network", "access account password mfa")
    out = []
    for t in texts:
        v = np.array([sum(w in t.lower() for w in topic.split()) for topic in topics], dtype=np.float32) + 0.01
        out.append(v / np.linalg.norm(v))
    return np.vstack(out)


@pytest.mark.skipif(not os.getenv("PGVECTOR_TEST_URL"), reason="needs PostgreSQL with pgvector (PGVECTOR_TEST_URL)")
def test_pgvector_store_matches_memory_store(client, monkeypatch, pdf_bytes):
    """Feature 31: dense search in Postgres returns what the in-memory search returns; deletes cascade."""
    from sqlalchemy import create_engine, text

    from app import db
    from app.config import get_settings
    from app.services import vector_store

    url = os.environ["PGVECTOR_TEST_URL"]
    with create_engine(url).begin() as conn:  # a throwaway test database: start empty
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("ENABLE_DENSE", "1")
    monkeypatch.setattr(models, "embed_passages", _keyword_vectors)
    monkeypatch.setattr(models, "embed_query", lambda q: _keyword_vectors([q])[0])
    monkeypatch.setenv("VECTOR_STORE", "pgvector")
    get_settings.cache_clear()
    db.reset()
    vector_store.reset()
    knowledge.reset()

    backup = _upload(client, pdf_bytes, "Backups are taken nightly and restore tests run every month.", "b.pdf")
    _upload(client, pdf_bytes, "Firewall rules deny inbound traffic by default.", "f.pdf")
    query = {"query": "how would we recover lost data", "k": 2}  # no keyword shared with the backup text
    with_pgvector = client.post("/search", json=query).json()
    assert with_pgvector["mode"] == "hybrid" and with_pgvector["results"][0]["citation"]["document"] == "b.pdf"
    with db.get_engine().connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM chunk_vectors")).scalar() == 2

    monkeypatch.setenv("VECTOR_STORE", "memory")
    get_settings.cache_clear()
    knowledge.reset()
    in_memory = client.post("/search", json=query).json()
    assert [r["citation"] for r in in_memory["results"]] == [r["citation"] for r in with_pgvector["results"]]

    monkeypatch.setenv("VECTOR_STORE", "pgvector")
    get_settings.cache_clear()
    assert client.delete(f"/documents/{backup['document_id']}").status_code == 200
    with db.get_engine().connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM chunk_vectors")).scalar() == 1  # cascaded with its chunks
    db.reset()
