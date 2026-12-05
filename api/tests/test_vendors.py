"""Vendor (third-party) risk assessments (feature 14)."""

from __future__ import annotations

import io
from datetime import UTC, datetime, timedelta

import pytest

from app.services import vendors

GOOD = "Yes, this is fully implemented across the whole company and reviewed every quarter."
BAD = "No, we do not do this."


def _answers(kind: str, text: str) -> dict[str, str]:
    return {q["control_id"]: text for q in vendors.questionnaire(kind)}


def test_questionnaires():
    full, lite = vendors.questionnaire("full"), vendors.questionnaire("lite")
    assert len(full) == 48 and len(lite) == 12
    assert len({q["domain"] for q in lite}) == 12
    with pytest.raises(ValueError):
        vendors.questionnaire("sig")


def test_risk_rating():
    assert vendors.risk_rating("high", 0.2) == "high"
    assert vendors.risk_rating("high", 0.9) == "low"
    assert vendors.risk_rating("low", 0.2) == "medium"
    assert vendors.risk_rating("low", 0.9) == "low"
    assert vendors.risk_rating("medium", None) is None


def test_link_flow_grading_review_and_metrics(client, anon_client, make_client):
    v = client.post("/vendors", json={"name": "Acme Payroll", "criticality": "high", "contact": "sec@acme.test"}).json()
    sent = client.post(f"/vendors/{v['id']}/assessments", json={"questionnaire": "lite"}).json()
    token = sent["token"]
    assert sent["path"] == f"/vendor-portal/{token}"

    # the vendor needs no account
    view = anon_client.get(f"/vendor-portal/{token}").json()
    assert view["vendor"] == "Acme Payroll" and len(view["questions"]) == 12 and view["draft"] == {}
    first = view["questions"][0]["control_id"]
    assert (
        anon_client.put(f"/vendor-portal/{token}/draft", json={"answers": {first: GOOD, "BOGUS": "x"}}).status_code
        == 200
    )
    assert anon_client.get(f"/vendor-portal/{token}").json()["draft"] == {first: GOOD}
    partial = anon_client.post(f"/vendor-portal/{token}/submit", json={"answers": {first: GOOD}})
    assert partial.status_code == 422

    answers = _answers("lite", BAD) | {first: GOOD}
    assert anon_client.post(f"/vendor-portal/{token}/submit", json={"answers": answers}).json()["answers"] == 12
    assert anon_client.post(f"/vendor-portal/{token}/submit", json={"answers": answers}).status_code == 409
    assert anon_client.get("/vendor-portal/" + "x" * 43).status_code == 404

    detail = client.get(f"/vendors/{v['id']}").json()
    a = detail["assessments"][0]
    assert a["status"] == "submitted" and a["answers"] == 12
    labels = {r["control_id"]: r["label"] for r in a["responses"]}
    assert labels[first] == "yes" and list(labels.values()).count("no") == 11
    assert detail["risk"] == "high" and detail["contact"] == "sec@acme.test"

    # a reviewer overrides one grade
    other = next(c for c in labels if c != first)
    assert (
        client.post(f"/vendors/assessments/{a['id']}/answers/{other}/review", json={"label": "yes"}).status_code == 200
    )
    assert client.get(f"/vendors/{v['id']}").json()["score"] == round(2 / 12, 3)
    m = client.get("/vendors/metrics").json()
    assert m["vendors_assessed"] == 1 and m["questionnaires_returned"] == 1 and m["answers_graded"] == 12
    assert m["reviewer_overrides"] == 1 and m["turnaround_days_median"] is not None
    assert 0 <= m["graded_automatically"] <= 1

    # tenants are isolated
    stranger = make_client(org_id="org_other")
    assert stranger.get(f"/vendors/{v['id']}").status_code == 404
    assert stranger.post(f"/vendors/assessments/{a['id']}/revoke").status_code == 404
    assert stranger.get("/vendors").json() == []


def test_expired_and_revoked_links(client, anon_client):
    from app.db import session_scope
    from app.models import VendorAssessment

    v = client.post("/vendors", json={"name": "Old Co"}).json()
    t1 = client.post(f"/vendors/{v['id']}/assessments", json={}).json()
    with session_scope() as s:
        s.get(VendorAssessment, t1["assessment_id"]).expires_at = datetime.now(UTC) - timedelta(days=1)
    assert anon_client.get(f"/vendor-portal/{t1['token']}").status_code == 404
    t2 = client.post(f"/vendors/{v['id']}/assessments", json={}).json()
    assert client.post(f"/vendors/assessments/{t2['assessment_id']}/revoke").status_code == 200
    assert anon_client.get(f"/vendor-portal/{t2['token']}").status_code == 404


def test_token_stored_only_as_hash(client):
    from app.db import session_scope
    from app.models import VendorAssessment

    v = client.post("/vendors", json={"name": "Hash Co"}).json()
    sent = client.post(f"/vendors/{v['id']}/assessments", json={}).json()
    with session_scope() as s:
        row = s.get(VendorAssessment, sent["assessment_id"])
        assert sent["token"] not in row.token_hash and len(row.token_hash) == 64


def test_import_completed_questionnaire_csv_and_xlsx(client):
    v = client.post("/vendors", json={"name": "Import Co"}).json()
    csv_text = (
        "Question ID,Question,Answer,Notes\n"
        'A1,"Is multi-factor authentication enforced for all remote and administrative access?",Yes,'
        '"Enforced for all staff via SSO, reviewed quarterly."\n'
        'A2,"Are backups of critical data performed and restore-tested regularly?",No,"Not yet."\n'
        "A3,What is your company's favourite colour today?,Blue,\n"
    )
    r = client.post(f"/vendors/{v['id']}/import", files={"file": ("caiq.csv", csv_text, "text/csv")}).json()
    assert r["rows"] == 3 and r["mapped_controls"] == 2 and r["unmapped_rows"] == 1
    detail = client.get(f"/vendors/{v['id']}").json()["assessments"][0]
    mapped = {x["control_id"]: x["label"] for x in detail["responses"]}
    assert mapped.get("AUTH-01") == "yes" and mapped.get("BCDR-01") == "no"
    assert detail["responses"][0]["source_question"]
    assert not any(x["auto"] for x in detail["responses"])  # imported matches are always reviewed

    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.append(["Ref", "Question Text", "Response", "Comments"])
    ws.append(["1", "Is multi-factor authentication enforced for all remote and administrative access?", "Yes", ""])
    buf = io.BytesIO()
    wb.save(buf)
    r = client.post(
        f"/vendors/{v['id']}/import",
        files={
            "file": ("sig.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        },
    )
    assert r.status_code == 200 and r.json()["mapped_controls"] == 1
    bad = client.post(f"/vendors/{v['id']}/import", files={"file": ("x.txt", "hello", "text/plain")})
    assert bad.status_code == 422
