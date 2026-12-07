"""Domain coverage / gap detection (feature 6)."""

from __future__ import annotations

import json

import numpy as np
import pytest

from app.services import coverage
from app.services.retrieval import models

POLICY = """# Information Security Policy

## Authentication
Multi-factor authentication is required for all remote access and privileged accounts.
Passwords must follow the password complexity requirements and credentials are rotated.
Single sign-on is used for every business application.

## Incident Response
The incident response plan is tested annually and incidents are escalated within one hour.
Post incident reviews are held after every major incident.
Incident handling roles are documented and the incident response team is on call.

## Physical Security
Visitor management is not in place and there is no CCTV at the office.
"""


def _fake_embed(texts):
    """One-hot embedding by the domain whose vocabulary a text mentions most (no model download)."""
    doms = coverage.domains()
    vecs = np.zeros((len(texts), len(doms)), dtype=np.float32)
    for i, text in enumerate(texts):
        hits = coverage.keyword_scores(text)
        best = max(doms, key=lambda d: hits[d])
        if hits[best]:
            vecs[i, doms.index(best)] = 1.0
        else:
            vecs[i, :] = 1 / np.sqrt(len(doms))  # uniform: similar to nothing in particular
    return vecs


@pytest.fixture
def fake_embeddings(monkeypatch):
    monkeypatch.setattr(models, "embed_passages", _fake_embed)
    coverage.reset()


def _by_domain(results):
    return {c.domain: c for c in results}


def test_vocabulary_covers_all_twelve_domains_and_the_kb_corpus():
    vocab = coverage.vocabulary()
    assert len(vocab) == 12
    data = json.loads(coverage.DATA.read_text())
    assigned = sum(len(v["terms"]) for v in vocab.values()) + len(data["general"])
    assert assigned >= 230  # the ~240 kb.py terms, deduplicated
    assert all(v["terms"] for v in vocab.values())


def test_keyword_method_counts_vocabulary_and_flags_missing_domains():
    res = _by_domain(coverage.analyse(POLICY, "keyword"))
    assert res["authentication"].score >= 5 and not res["authentication"].is_gap
    assert res["cloud_security"].score == 0 and res["cloud_security"].is_gap


def test_keyword_matches_phrases_across_hyphens_and_plurals():
    scores = coverage.keyword_scores("We run multi factor authentication and two firewalls.")
    assert scores["authentication"] >= 1 and scores["network_security"] >= 1


def test_semantic_graded_ignores_negated_mentions(fake_embeddings):
    plain = _by_domain(coverage.analyse(POLICY, "semantic", {"min_similarity": 0.5, "gap_below": 1}))
    graded = _by_domain(coverage.analyse(POLICY, "semantic_graded", {"min_similarity": 0.5, "gap_below": 1}))
    assert plain["physical_security"].sentences == 1 and not plain["physical_security"].is_gap
    # "...is not in place and there is no CCTV" is evidence of a gap, not coverage
    assert graded["physical_security"].score == 0 and graded["physical_security"].is_gap
    assert graded["incident_response"].score >= 2 and not graded["incident_response"].is_gap
    assert graded["incident_response"].evidence[0]["sentence"]


def test_hybrid_adds_keyword_and_graded_evidence(fake_embeddings):
    kw = _by_domain(coverage.analyse(POLICY, "keyword"))
    graded = _by_domain(coverage.analyse(POLICY, "semantic_graded", {"min_similarity": 0.5}))
    hybrid = _by_domain(coverage.analyse(POLICY, "hybrid", {"min_similarity": 0.5}))
    for d in ("authentication", "incident_response"):
        assert hybrid[d].score == pytest.approx(kw[d].score + graded[d].score)


def test_unknown_method_rejected():
    with pytest.raises(ValueError):
        coverage.analyse(POLICY, "magic")


def test_sentences_carry_their_section_heading():
    units = coverage.document_sentences(POLICY)
    assert (
        "The incident response plan is tested annually and incidents are escalated within one hour.",
        "Incident Response",
    ) in units


def test_default_method_without_embeddings_is_keyword():
    assert coverage.default_method() == "keyword"  # ENABLE_DENSE=0 in tests


def _upload(client):
    r = client.post("/upload", files={"file": ("policy.md", POLICY.encode(), "text/markdown")})
    assert r.status_code == 200


def test_coverage_endpoint(client):
    assert client.get("/coverage").status_code == 404
    _upload(client)
    body = client.get("/coverage").json()
    assert body["method"] == "keyword" and body["documents"] == 1
    assert len(body["domains"]) == 12
    assert "cloud_security" in body["gaps"] and "authentication" not in body["gaps"]
    assert all(0 <= d["strength"] <= 1 for d in body["domains"])
    assert client.get("/coverage?method=magic").status_code == 422


def test_coverage_is_per_tenant(make_client):
    a, b = make_client(org_id="org_a"), make_client(org_id="org_b")
    _upload(a)
    assert a.get("/coverage").status_code == 200
    assert b.get("/coverage").status_code == 404
