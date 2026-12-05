"""Drafting questionnaire answers from uploaded policies."""

from __future__ import annotations

from app.services import prefill
from app.services.retrieval import HybridIndex, chunk_text

POLICY = """# Access Control Policy

## Authentication
Multi-factor authentication is mandatory for all remote access, VPN connections and privileged accounts.

## Backups
Backups of production systems are taken nightly and stored offline in an immutable vault.
"""


def _drafts(text=POLICY, **kw):
    index = HybridIndex(chunk_text(text, "d"), dense=False)
    return {d.control_id: d for d in prefill.draft_from_index(index, mode="bm25", **kw)}


def test_drafts_cover_every_control_with_status():
    drafts = _drafts()
    assert len(drafts) == 48
    assert {d.status for d in drafts.values()} <= {"drafted", "suggested", "no_evidence"}


def test_documented_control_is_drafted_with_citation():
    d = _drafts(min_relevance=0.4, min_confidence=0.5)["AUTH-01"]
    assert d.status == "drafted" and d.label == "yes"
    assert "Multi-factor authentication is mandatory" in d.citations[0]["quote"]
    assert d.citations[0]["section"].endswith("Authentication")


def test_undocumented_control_has_no_evidence():
    d = _drafts(min_relevance=0.5)["PHY-04"]  # CCTV is not mentioned
    assert d.status == "no_evidence" and d.label is None


def test_empty_index_asks_everything():
    drafts = prefill.draft_from_index(HybridIndex([], dense=False), mode="bm25")
    s = prefill.summary(drafts)
    assert s["drafted"] == 0 and s["questions_to_ask"] == 48 and s["auto_answered_share"] == 0


def test_relevance_uses_reranker_when_available():
    from app.services.retrieval.index import SearchHit

    chunk = chunk_text("Backups are tested monthly.", "d")[0]
    assert prefill._relevance("q", SearchHit(chunk, 1.0, {"rerank": 0.0})) == (0.5, "rerank")
    assert prefill._relevance("q", SearchHit(chunk, 1.0, {"dense": 0.8, "bm25": 3})) == (0.8, "dense")
    assert prefill._relevance("backup testing", SearchHit(chunk, 1.0, {"bm25": 2.0})) == (1.0, "keyword")


def test_prefill_endpoint_and_accept(client, pdf_bytes):
    text = "Multi-factor authentication is mandatory for all remote access, VPN connections and privileged accounts."
    client.post("/upload", files={"file": ("policy.pdf", pdf_bytes(text), "application/pdf")})
    body = client.post("/prefill").json()
    assert body["summary"]["controls"] == 48
    auth = next(d for d in body["drafts"] if d["control_id"] == "AUTH-01")
    assert auth["citations"] and auth["citations"][0]["document"] == "policy.pdf"

    r = client.post(
        "/prefill/accept",
        json={
            "drafts": [
                {"control_id": "AUTH-01", "label": "yes", "maturity": 3, "evidence": auth["citations"][0]["quote"]}
            ]
        },
    )
    assert r.json() == {"accepted": 1}
    report = {f["framework"]: f for f in client.get("/readiness").json()["frameworks"]}
    assert report["iso_27001_2022"]["assessed_controls"] == 1 and report["iso_27001_2022"]["readiness"] > 0


def test_accept_rejects_unknown_control_and_bad_label(client):
    bad = client.post("/prefill/accept", json={"drafts": [{"control_id": "X-1", "label": "yes"}]})
    assert bad.status_code == 404
    invalid = client.post("/prefill/accept", json={"drafts": [{"control_id": "AUTH-01", "label": "maybe"}]})
    assert invalid.status_code == 422
