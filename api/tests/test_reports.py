"""Executive and technical reports (feature 15)."""

from __future__ import annotations

import io
import zipfile

from app.services import controls, reports
from app.services.grading.rules import Grade

TENANT = "org_test"


def _answer(cid: str, label: str) -> None:
    controls.record_response(TENANT, cid, f"Our answer for {cid}.", Grade(label=label, maturity=None, confidence=0.9))


def _seed() -> None:
    for i, c in enumerate(controls.controls()):
        _answer(c["id"], ("yes", "partial", "no")[i % 3])


def test_letter_grades_and_radar_geometry():
    assert [reports.letter(s) for s in (100, 85, 84.9, 70, 55, 40, 39.9, 0)] == list("AABBCDFF")
    pts = reports.radar_points([100, 50, 0, 100], 0, 0, 10)
    assert pts[0] == (0, -10) and abs(pts[1][0] - 5) < 1e-9 and abs(pts[2][1]) < 1e-9


def test_summary_content(client):
    _seed()
    r = client.get("/reports/summary", params={"organisation": "Acme <script>"}).json()
    assert r["organisation"] == "Acme script"
    assert r["grade"] == reports.letter(r["score"]) and r["answered"] == r["controls"] == 48
    assert len(r["domains"]) == 12 and all(0 <= d["score"] <= 100 for d in r["domains"])
    assert 1 <= len(r["actions"]) <= 5 and r["risk"]["expected_annual_loss"] > 0
    assert len(r["appendix"]) == 48
    by_id = {c["control_id"]: c for c in r["appendix"]}
    first = controls.controls()[0]["id"]
    assert (
        by_id[first]["label"] == "yes"
        and by_id[first]["risk_level"] == "Low"
        and by_id[first]["recommendation"] is None
    )
    assert by_id[first]["answer"] == f"Our answer for {first}."
    assert any(c["recommendation"] for c in r["appendix"] if c["label"] == "no")


def test_empty_assessment_still_renders(client):
    r = client.get("/reports/summary").json()
    assert r["answered"] == 0 and r["grade"] == "F"
    assert client.get("/reports/download/pdf").status_code == 200


def test_downloads_are_valid_files_and_metrics(client):
    _seed()
    pdf = client.get("/reports/download/pdf", params={"organisation": "Acme"})
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert pdf.headers["content-type"] == "application/pdf" and "attachment" in pdf.headers["content-disposition"]

    docx = client.get("/reports/download/docx").content
    from docx import Document

    doc = Document(io.BytesIO(docx))
    assert any("Executive summary" in p.text for p in doc.paragraphs)
    assert len(doc.inline_shapes) == 1  # the radar chart

    xlsx = client.get("/reports/download/xlsx").content
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(xlsx))
    assert wb.sheetnames == ["Summary", "Risk Assessment Report", "Top actions"]
    sheet = wb["Risk Assessment Report"]
    assert sheet.max_row == 49 and sheet["D2"].value in ("Low", "Medium", "High")
    assert "xl/charts/chart1.xml" in zipfile.ZipFile(io.BytesIO(xlsx)).namelist()

    assert client.get("/reports/download/html").status_code == 404
    assert client.post("/reports/feedback", json={"score": 11}).status_code == 422
    for s in (10, 9, 7, 3):
        client.post("/reports/feedback", json={"score": s})
    m = client.get("/reports/metrics").json()
    assert m["reports"] == 3 and m["by_format"] == {"pdf": 1, "docx": 1, "xlsx": 1}
    assert m["seconds_p95"] > 0 and m["charts_mean"] == 1 and m["sections_mean"] > 1
    assert m["ratings"] == 4 and m["nps"] == 25  # (2 promoters - 1 detractor) / 4


def test_reports_are_per_tenant(client, make_client):
    _seed()
    client.get("/reports/download/xlsx")
    other = make_client(org_id="org_other")
    assert other.get("/reports/summary").json()["answered"] == 0
    assert other.get("/reports/metrics").json()["reports"] == 0


def test_evidence_citations_from_uploaded_documents(client, pdf_bytes):
    _seed()
    text = "Multi-factor authentication is enforced for all remote access and administrator accounts via SSO."
    assert client.post("/upload", files={"file": ("policy.pdf", pdf_bytes(text), "application/pdf")}).status_code == 200
    r = client.get("/reports/summary", params={"evidence": True}).json()
    cited = [e for c in r["appendix"] for e in c["evidence"]]
    assert cited and all(e["document"] == "policy.pdf" for e in cited)
    assert client.get("/reports/download/pdf").status_code == 200
