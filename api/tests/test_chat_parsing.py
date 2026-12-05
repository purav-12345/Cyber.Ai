"""Streaming chat, saved sessions, more file types and background parsing (feature 19)."""

from __future__ import annotations

import io
import json
import shutil

import pytest

from app.services import jobs, parsing


def _events(text: str) -> list[tuple[str, dict]]:
    out = []
    for block in text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        out.append((lines["event"], json.loads(lines["data"])))
    return out


def _upload(client, pdf_bytes, text, name="policy.pdf"):
    r = client.post("/upload", files={"file": (name, pdf_bytes(text), "application/pdf")})
    assert r.status_code == 200, r.text


def test_chat_streams_and_saves_session(client, make_client, pdf_bytes):
    _upload(client, pdf_bytes, "Multi-factor authentication is required for all remote access and administrators.")
    s = client.post("/chat/sessions", json={}).json()
    r = client.post(f"/chat/sessions/{s['id']}/messages", json={"content": "Is MFA required for remote access?"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    events = _events(r.text)
    kinds = [e for e, _ in events]
    assert kinds[0] == "citations" and kinds[-1] == "done" and kinds.count("token") > 3
    answer = "".join(d["text"] for e, d in events if e == "token")
    assert "Multi-factor authentication" in answer and answer.startswith("[1]")
    done = events[-1][1]
    assert done["mode"] == "extractive" and 0 < done["first_token_ms"] <= done["total_ms"]

    # survives a page refresh: the session and both messages are stored
    saved = client.get(f"/chat/sessions/{s['id']}").json()
    assert saved["title"] == "Is MFA required for remote access?"
    assert [m["role"] for m in saved["messages"]] == ["user", "assistant"]
    assert saved["messages"][1]["content"] == answer.strip() and saved["messages"][1]["citations"]
    assert [x["id"] for x in client.get("/chat/sessions").json()] == [s["id"]]

    # private to the user, and to the organisation
    for other in (make_client(sub="user_2"), make_client(org_id="org_other")):
        assert other.get(f"/chat/sessions/{s['id']}").status_code == 404
        assert other.post(f"/chat/sessions/{s['id']}/messages", json={"content": "hello there"}).status_code == 404

    m = client.get("/chat/metrics").json()
    assert m["answers"] == 1 and m["by_mode"]["extractive"] == 1 and m["first_token_ms"]["p95"] > 0
    assert client.delete(f"/chat/sessions/{s['id']}").status_code == 200
    assert client.get("/chat/sessions").json() == []


def test_chat_without_documents(client):
    s = client.post("/chat/sessions", json={}).json()
    events = _events(client.post(f"/chat/sessions/{s['id']}/messages", json={"content": "anything?"}).text)
    assert events[-1][1]["mode"] == "none" and events[0][1]["citations"] == []


def test_spreadsheets_and_csv_are_documents(client):
    from openpyxl import Workbook

    wb = Workbook()
    wb.active.title = "Access"
    wb.active.append(["Control", "Status"])
    wb.active.append(["Quarterly access reviews", "Implemented for all systems"])
    buf = io.BytesIO()
    wb.save(buf)
    xlsx = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    r = client.post("/upload", files={"file": ("controls.xlsx", buf.getvalue(), xlsx)})
    assert r.status_code == 200 and r.json()["parser"] == "openpyxl"
    r = client.post("/upload", files={"file": ("assets.csv", b"asset,owner\nlaptop fleet,IT\n", "text/csv")})
    assert r.status_code == 200 and r.json()["parser"] == "csv"
    hits = client.post("/search", json={"query": "access reviews"}).json()["results"]
    assert hits and "Quarterly access reviews" in hits[0]["text"]
    assert parsing.parse(b"a|b,c\n", ".csv").text == "| a/b | c |"


def _scanned_pdf(text: str) -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (1700, 2200), "white")
    ImageDraw.Draw(img).text((100, 200), text, fill="black", font=ImageFont.load_default(size=40))
    buf = io.BytesIO()
    img.save(buf, format="PDF", resolution=200)
    return buf.getvalue()


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="needs the tesseract binary")
def test_scanned_pdf_is_ocrd_in_a_background_job(client):
    pytest.importorskip("pypdfium2")
    pdf = _scanned_pdf("Backups are encrypted and restore-tested every quarter.")
    r = client.post("/upload", params={"background": True}, files={"file": ("scan.pdf", pdf, "application/pdf")})
    assert r.status_code == 202
    job = r.json()["job"]
    assert job["status"] in ("queued", "parsing", "indexing", "done")
    jobs.wait(job["id"])
    done = client.get(f"/jobs/{job['id']}").json()
    assert done["status"] == "done" and done["progress"] == 1.0 and done["parser"] == "tesseract"
    assert done["document_id"] and any(
        d["id"] == done["document_id"] for d in client.get("/documents").json()["documents"]
    )
    hits = client.post("/search", json={"query": "restore tested backups"}).json()["results"]
    assert hits and "restore" in hits[0]["text"].lower()


def test_failed_background_job_and_metrics(client, make_client, monkeypatch):
    monkeypatch.setenv("ENABLE_OCR", "0")
    from app.config import get_settings

    get_settings.cache_clear()
    pdf = _scanned_pdf("Nothing readable without OCR.")
    job = client.post(
        "/upload", params={"background": True}, files={"file": ("scan.pdf", pdf, "application/pdf")}
    ).json()["job"]
    jobs.wait(job["id"])
    failed = client.get(f"/jobs/{job['id']}").json()
    assert failed["status"] == "failed" and "No text" in failed["message"]
    client.post("/upload", files={"file": ("a.txt", b"Plain text policy about passwords.", "text/plain")})
    m = client.get("/jobs/metrics").json()
    assert (
        m["finished"] == 2 and m["by_type"][".pdf"]["success_rate"] == 0 and m["by_type"][".txt"]["success_rate"] == 1
    )
    assert [j["status"] for j in client.get("/jobs").json()] == ["done", "failed"]
    assert make_client(org_id="org_other").get(f"/jobs/{job['id']}").status_code == 404


def test_jobs_interrupted_by_a_restart_are_marked_failed(client):
    from app.db import session_scope
    from app.models import ParseJob

    with session_scope() as session:
        session.add(ParseJob(id="stale", tenant_id="org_test", filename="a.pdf", status="parsing", extension=".pdf"))
    jobs.reset()  # a new process: the pool starts afresh
    r = client.post(
        "/upload?background=true", files={"file": ("n.txt", b"Backups run nightly and are tested.", "text/plain")}
    )
    assert r.status_code == 202
    jobs.wait(r.json()["job"]["id"])
    stale = client.get("/jobs/stale").json()
    assert stale["status"] == "failed" and "restart" in stale["message"]
    assert client.get(f"/jobs/{r.json()['job']['id']}").json()["status"] == "done"


def test_ocr_thread_limit_applies_to_tesseract_only(monkeypatch):
    """OMP_THREAD_LIMIT=1 must not be set on the API process: it would run llama.cpp on one core."""
    import os

    from app.services import parsing

    monkeypatch.delenv("OMP_THREAD_LIMIT", raising=False)
    pt = parsing._pytesseract()
    assert "OMP_THREAD_LIMIT" not in os.environ
    env = dict(pt.pytesseract.subprocess_args()["env"].items())
    assert env["OMP_THREAD_LIMIT"] == "1" and env["PATH"] == os.environ["PATH"]
