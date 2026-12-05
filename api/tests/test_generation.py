"""Policy and tabletop exercise generation (feature 11)."""

from __future__ import annotations

import io
import re

import pytest

from app.services import controls, generation


def test_every_control_has_policy_text():
    cov = generation.template_coverage()
    assert len(cov) == 12
    for d in cov:
        assert d["controls_with_statements"] == d["controls"] == 4
        assert d["requirements_referenced"] == d["mapped_requirements"]


def test_policy_is_filled_and_lists_gaps():
    details = generation.OrgDetails(org_name="Acme Ltd", security_owner="the CISO", framework="nist_csf_2_0")
    doc = generation.policy("authentication", details, {"AUTH-01": "yes", "AUTH-02": "partial"})
    md = doc["markdown"]
    assert doc["title"] == "Acme Ltd Authentication Policy"
    assert "The CISO owns this policy" in md and "{" not in md
    assert "NIST CSF 2.0: PR.AA-03" in md
    gaps = {g["control_id"]: g["status"] for g in doc["implementation_gaps"]}
    assert gaps == {"AUTH-02": "partial", "AUTH-03": "not assessed", "AUTH-04": "not assessed"}
    assert doc["words"] > 200


def test_user_details_cannot_inject_markup():
    doc = generation.policy("compliance", generation.OrgDetails(org_name="Evil\n# Heading <script>"))
    assert "<script>" not in doc["markdown"] and "\n# Heading" not in doc["markdown"]


def test_invalid_details():
    with pytest.raises(ValueError):
        generation.policy("compliance", generation.OrgDetails(framework="made-up"))
    with pytest.raises(ValueError):
        generation.policy("compliance", generation.OrgDetails(effective_date="tomorrow"))
    with pytest.raises(KeyError):
        generation.policy("nope", generation.OrgDetails())


def test_attack_chain_follows_tactics_and_uses_missing_controls():
    chain = generation.attack_chain({})
    assert [s["stage"] for s in chain] == [s for s, _ in generation.STAGES]
    assert len({s["technique"] for s in chain}) == len(chain)
    assert all(s["status"] == "exposed" for s in chain)
    assert chain[0]["technique"] == "T1566"  # phishing: most used initial access technique
    labels = {c["id"]: "yes" for c in controls.controls()}
    assert all(s["status"] == "mitigated" and not s["missing_controls"] for s in generation.attack_chain(labels))


def test_tabletop_structure():
    doc = generation.tabletop(generation.OrgDetails(org_name="Acme Ltd", industry="retail"), {"AUTH-01": "no"})
    assert len(doc["modules"]) == 5 and doc["hotwash"] and doc["objectives"]
    assert all(len(m["discussion_questions"]) >= 2 for m in doc["modules"])
    assert any("AUTH-01" in q for m in doc["modules"] for q in m["discussion_questions"])
    assert "a retail organisation such as Acme Ltd" in doc["scenario"]
    assert "https://attack.mitre.org/techniques/T1566/" in doc["markdown"]


def test_docx_export_round_trip():
    from docx import Document

    md = generation.policy("incident_response", generation.OrgDetails(org_name="Acme"))["markdown"]
    d = Document(io.BytesIO(generation.to_docx(md)))
    text = "\n".join(p.text for p in d.paragraphs)
    assert "Acme Incident Response Policy" in text and "Purpose" in text
    assert len(d.tables) == 1  # implementation gaps annex


def test_endpoints_and_metrics(make_client):
    client = make_client(org_id="org_gen")
    body = client.get("/generate/policies").json()
    assert body["documents_uploaded"] is False and len(body["missing"]) == 12
    r = client.post("/generate/policy", json={"domain": "incident_response", "details": {"org_name": "Acme"}})
    doc = r.json()
    assert r.status_code == 200 and doc["title"] == "Acme Incident Response Policy"
    md = client.post("/generate/policy", params={"format": "markdown"}, json={"domain": "authentication"})
    assert md.headers["content-type"].startswith("text/markdown") and md.text.startswith("# ")
    docx = client.post("/generate/tabletop", params={"format": "docx"}, json={})
    assert docx.status_code == 200 and docx.content[:2] == b"PK"
    assert client.post("/generate/policy", json={"domain": "nope"}).status_code == 404
    bad = {"domain": "compliance", "details": {"framework": "x"}}
    assert client.post("/generate/policy", json=bad).status_code == 422
    assert client.post("/generate/policy", params={"format": "pdf"}, json={"domain": "compliance"}).status_code == 422

    review = {"rating": 4, "hours_to_draft": 6}
    assert client.post(f"/generate/documents/{doc['document_id']}/review", json=review).status_code == 200
    assert client.post(f"/generate/documents/{doc['document_id']}/review", json={"rating": 9}).status_code == 422
    m = client.get("/generate/metrics").json()
    assert m == {
        "policies_generated": 2,
        "exercises_generated": 1,
        "domains_with_policy": ["authentication", "incident_response"],
        "reviews": 1,
        "mean_rating": 4.0,
        "estimated_drafting_hours_saved": 6.0,
    }
    other = make_client(org_id="org_other")
    assert other.post(f"/generate/documents/{doc['document_id']}/review", json=review).status_code == 404
    assert other.get("/generate/metrics").json()["policies_generated"] == 0


def test_missing_policies_follow_coverage(client):
    policy = (
        "# Incident Response Plan\n\n"
        + "Incident response team handles security incidents and breach notification. " * 20
    )
    client.post("/upload", files={"file": ("ir.md", policy.encode(), "text/markdown")})
    body = client.get("/generate/policies").json()
    assert body["documents_uploaded"] and "incident_response" not in body["missing"]
    assert len(body["missing"]) >= 10
    assert re.match(r"^[a-z_]+$", body["missing"][0])
