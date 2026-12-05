"""Chunking, BM25, hybrid fusion, parsing and the search/ask endpoints."""

from __future__ import annotations

import io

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
