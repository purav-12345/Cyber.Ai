import csv

from app.services import llm


def test_root_and_health(client):
    assert client.get("/").json()["service"] == "cyber-ai-api"
    body = client.get("/health").json()
    assert body == {"status": "ok", "checks": {"api": "ok"}}


def test_questions_come_from_the_control_library(client):
    questions = client.get("/questions").json()["questions"]
    assert len(questions) == 48
    assert questions[0] == {
        "id": "AUTH-01",
        "topic": "Authentication",
        "domain": "authentication",
        "question": "Is multi-factor authentication required for remote and privileged access?",
    }


def test_positive_answer(client):
    r = client.post("/answer", json={"question": "Q?", "answer": "Yes, we do"}).json()
    assert r["message"] == "Positive response received"
    assert r["grade"]["label"] == "yes" and not r["grade"]["needs_follow_up"]


def test_negative_answer_generates_follow_up(client, monkeypatch):
    captured = {}

    def fake(reason, sources=None):
        captured["reason"] = reason
        return "What prevents you from doing so?"

    monkeypatch.setattr(llm, "generate_follow_up_question", fake)
    r = client.post("/answer", json={"question": "Is there a firewall?", "answer": " No "})
    assert r.json()["follow_up_question"] == "What prevents you from doing so?"
    assert r.json()["grade"]["label"] == "no"
    assert "Is there a firewall?" in captured["reason"]


def test_negative_answer_without_llm_uses_fallback_question(client, monkeypatch):
    monkeypatch.setenv("ENABLE_LLM", "0")
    from app.config import get_settings

    get_settings.cache_clear()
    r = client.post("/answer", json={"question": "Q?", "answer": "We don't have one."})
    assert r.status_code == 200
    assert "compensating control" in r.json()["follow_up_question"]


def test_save_results_writes_csv(client, tmp_path):
    r = client.post("/save_results", json={"results": {"Q1": "Yes", "Q2": "No"}})
    assert r.status_code == 200
    from app.config import get_settings

    path = next(get_settings().data_dir.rglob("questions_answers.csv"))
    rows = list(csv.reader(path.open()))
    assert rows == [["Question", "Answer"], ["Q1", "Yes"], ["Q2", "No"]]


def test_vulnerabilities_fallback(client, pdf_file):
    text = "Our firewall blocks traffic. Phishing awareness training. Phishing tests quarterly."
    r = client.post("/vulnerabilities/", files=pdf_file(text))
    assert r.status_code == 200
    body = r.json()
    assert body["vulnerabilities"] == ["phishing", "firewall"]
    assert body["top_candidates"][0]["term"] in {"firewall", "phishing"}


def test_vulnerabilities_rejects_non_pdf(client):
    r = client.post("/vulnerabilities/", files={"pdf": ("x.pdf", b"not a pdf", "application/pdf")})
    assert r.status_code == 415


def test_vulnerabilities_rejects_corrupt_pdf(client):
    r = client.post("/vulnerabilities/", files={"pdf": ("x.pdf", b"%PDF-1.4 garbage", "application/pdf")})
    assert r.status_code == 400


def test_upload_works_without_llm(client, monkeypatch, pdf_bytes):
    monkeypatch.setenv("ENABLE_LLM", "0")
    from app.config import get_settings

    get_settings.cache_clear()
    r = client.post("/upload", files={"file": ("doc.pdf", pdf_bytes("Backups are tested monthly."), "application/pdf")})
    assert r.status_code == 200
    assert r.json()["chunks"] == 1


def test_summarize(client, monkeypatch, pdf_bytes):
    monkeypatch.setattr(llm, "summarize_document", lambda folder, name: ["point one"])
    r = client.post(
        "/summarize", files={"file": ("doc.pdf", pdf_bytes("Backups are tested every month."), "application/pdf")}
    )
    assert r.json() == {"summary": ["point one"]}


def test_health_reports_database(client, monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'h.db'}")
    from app.config import get_settings

    get_settings.cache_clear()
    assert client.get("/health").json()["checks"]["database"] == "ok"


def test_health_degraded_when_redis_unreachable(client, monkeypatch):
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")
    from app.config import get_settings

    get_settings.cache_clear()
    body = client.get("/health").json()
    assert body["status"] == "degraded"
    assert body["checks"]["redis"].startswith("error")
