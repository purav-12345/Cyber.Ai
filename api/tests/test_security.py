"""Security regression suite (OWASP ASVS-oriented checks).

Each test encodes one attack or control. Run with ``pytest -m security``.
"""

from __future__ import annotations

import io
import time

import pytest

pytestmark = pytest.mark.security

PROTECTED = [
    ("get", "/questions", None),
    ("post", "/answer", {"json": {"question": "Q?", "answer": "yes"}}),
    ("post", "/save_results", {"json": {"results": {"Q": "A"}}}),
    ("post", "/upload", {"files": {"file": ("a.pdf", b"%PDF-1.4", "application/pdf")}}),
    ("post", "/summarize", {"files": {"file": ("a.pdf", b"%PDF-1.4", "application/pdf")}}),
    ("post", "/vulnerabilities/", {"files": {"pdf": ("a.pdf", b"%PDF-1.4", "application/pdf")}}),
]


# --- V2/V3: authentication --------------------------------------------------


@pytest.mark.parametrize(("method", "path", "kwargs"), PROTECTED)
def test_endpoints_require_authentication(anon_client, method, path, kwargs):
    r = getattr(anon_client, method)(path, **(kwargs or {}))
    assert r.status_code == 401, f"{method.upper()} {path} is reachable without a token"


def test_public_endpoints_stay_public(anon_client):
    assert anon_client.get("/").status_code == 200
    assert anon_client.get("/health").status_code == 200


@pytest.mark.parametrize(
    "claims",
    [
        {"exp": int(time.time()) - 60},  # expired
        {"nbf": int(time.time()) + 3600},  # not yet valid
        {"azp": "https://evil.example"},  # token minted for another site
    ],
    ids=["expired", "not-yet-valid", "wrong-authorized-party"],
)
def test_invalid_tokens_rejected(anon_client, make_token, claims):
    r = anon_client.get("/questions", headers={"Authorization": f"Bearer {make_token(**claims)}"})
    assert r.status_code == 401


def test_token_signed_with_other_key_rejected(anon_client, make_token):
    token = make_token(foreign_key=True)
    r = anon_client.get("/questions", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401


def test_alg_none_token_rejected(anon_client):
    import jwt

    token = jwt.encode({"sub": "user_x", "exp": int(time.time()) + 60}, key=None, algorithm="none")
    r = anon_client.get("/questions", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401


# --- V12: files and resources ------------------------------------------------


def test_upload_filename_cannot_escape_data_dir(client, monkeypatch, tmp_path):
    from app.services import llm

    monkeypatch.setattr(llm, "parse_file", lambda folder, name: [])
    escape_target = tmp_path / "escaped.pdf"
    r = client.post(
        "/upload",
        files={"file": ("../../escaped.pdf", b"%PDF-1.4\n%%EOF", "application/pdf")},
    )
    assert r.status_code in (200, 400, 415)
    assert not escape_target.exists()
    assert not (tmp_path / "data" / "escaped.pdf").exists()


@pytest.mark.parametrize("filename", ["malware.exe", "shell.sh", "page.html", "noextension"])
def test_upload_rejects_disallowed_extensions(client, filename):
    r = client.post("/upload", files={"file": (filename, b"%PDF-1.4", "application/octet-stream")})
    assert r.status_code == 415


def test_upload_rejects_spoofed_content(client):
    # .pdf extension but an executable's magic bytes.
    r = client.post("/upload", files={"file": ("report.pdf", b"MZ\x90\x00binary", "application/pdf")})
    assert r.status_code == 415


def test_upload_enforces_size_limit(client, monkeypatch):
    monkeypatch.setenv("MAX_UPLOAD_MB", "1")
    from app.config import get_settings

    get_settings.cache_clear()
    big = b"%PDF-1.4\n" + b"0" * (1024 * 1024 + 10)
    r = client.post("/vulnerabilities/", files={"pdf": ("big.pdf", big, "application/pdf")})
    assert r.status_code == 413


def test_uploaded_files_are_encrypted_at_rest(client, monkeypatch):
    from app.config import get_settings
    from app.services import llm

    seen = {}

    def fake_parse(folder, name):
        seen["plaintext"] = (folder / name).read_bytes()
        return [{"text": "chunk"}]

    monkeypatch.setattr(llm, "parse_file", fake_parse)
    marker = b"%PDF-1.4\nSECRET-NETWORK-DIAGRAM\n%%EOF"
    assert client.post("/upload", files={"file": ("net.pdf", marker, "application/pdf")}).status_code == 200
    assert seen["plaintext"] == marker  # the parser still sees the real document
    stored = [p for p in get_settings().data_dir.rglob("*") if p.is_file()]
    assert stored, "upload was not persisted"
    assert all(b"SECRET-NETWORK-DIAGRAM" not in p.read_bytes() for p in stored)


# --- V4: access control / tenant isolation -----------------------------------


def test_tenants_cannot_see_each_others_documents(make_client, monkeypatch):
    from app.services import llm

    monkeypatch.setattr(llm, "parse_file", lambda folder, name: [{"text": "Org A firewall rules"}])
    seen_sources = []
    monkeypatch.setattr(
        llm, "generate_follow_up_question", lambda reason, sources=None: seen_sources.append(sources) or "?"
    )
    org_a = make_client(org_id="org_a")
    org_b = make_client(org_id="org_b")

    org_a.post("/upload", files={"file": ("a.pdf", b"%PDF-1.4\n%%EOF", "application/pdf")})
    org_b.post("/answer", json={"question": "Firewall?", "answer": "no"})
    org_a.post("/answer", json={"question": "Firewall?", "answer": "no"})

    assert seen_sources[0] in (None, [])  # org B sees nothing from org A
    assert seen_sources[1] == [{"text": "Org A firewall rules"}]


def test_saved_results_are_scoped_per_tenant(make_client):
    from app.config import get_settings

    make_client(org_id="org_a").post("/save_results", json={"results": {"Q": "A-secret"}})
    make_client(org_id="org_b").post("/save_results", json={"results": {"Q": "B"}})
    files = list(get_settings().data_dir.rglob("questions_answers.csv"))
    assert len(files) == 2


# --- V5: output encoding ----------------------------------------------------


def test_csv_export_neutralises_formula_injection(client):
    from app.config import get_settings

    client.post("/save_results", json={"results": {'=HYPERLINK("http://evil")': "+cmd|' /C calc'!A0"}})
    content = next(get_settings().data_dir.rglob("questions_answers.csv")).read_text()
    for line in content.splitlines()[1:]:
        for cell in line.split(","):
            assert not cell.strip('"').startswith(("=", "+", "-", "@"))


def test_errors_do_not_leak_internal_details(client, monkeypatch):
    from app.services import llm

    def boom(folder, name):
        raise RuntimeError("/srv/secret/path password=hunter2")

    monkeypatch.setattr(llm, "summarize_document", boom)
    r = client.post("/summarize", files={"file": ("a.pdf", b"%PDF-1.4\n%%EOF", "application/pdf")})
    assert r.status_code == 500
    assert "hunter2" not in r.text and "/srv/secret" not in r.text


# --- V14: configuration -----------------------------------------------------


def test_cors_rejects_unknown_origin(anon_client):
    r = anon_client.options(
        "/questions",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert r.headers.get("access-control-allow-origin") not in ("*", "https://evil.example")


def test_cors_allows_configured_origin(anon_client):
    r = anon_client.options(
        "/questions",
        headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "GET"},
    )
    assert r.headers.get("access-control-allow-origin") == "http://localhost:3000"


def test_security_headers_present(anon_client):
    headers = anon_client.get("/health").headers
    assert headers.get("x-content-type-options") == "nosniff"
    assert headers.get("x-frame-options") == "DENY"
    assert "no-store" in headers.get("cache-control", "")
    assert headers.get("referrer-policy") == "no-referrer"


def test_rate_limit_returns_429(client, monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "5")
    from app.config import get_settings

    get_settings.cache_clear()
    codes = [client.get("/questions").status_code for _ in range(8)]
    assert codes[:5] == [200] * 5
    assert 429 in codes[5:]


# --- V7: logging ------------------------------------------------------------


def test_requests_are_audit_logged(client):
    from app.services import audit

    client.get("/questions")
    client.post("/save_results", json={"results": {"Q": "A"}})
    events = audit.recent_events(limit=10)
    actions = [(e["method"], e["path"], e["status_code"]) for e in events]
    assert ("POST", "/save_results", 200) in actions
    assert all(e["tenant_id"] == "org_test" for e in events)
    assert all("Authorization" not in str(e) for e in events)


def test_securebert_download_is_pinned():
    from app.services import securebert

    assert len(securebert.MODEL_REVISION) == 40


def test_stream_read_is_bounded():
    """Uploads are read in chunks, never with an unbounded read()."""
    from app.services import uploads

    data = io.BytesIO(b"x" * 100)
    with pytest.raises(uploads.UploadTooLarge):
        uploads.read_limited(data, max_bytes=50)
