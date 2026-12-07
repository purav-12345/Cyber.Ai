from __future__ import annotations

import io
import time

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from fpdf import FPDF

ISSUER = "https://test.clerk.accounts.dev"
AUTHORIZED_PARTY = "http://localhost:3000"


def _rsa_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


_SIGNING_KEY = _rsa_key()
_FOREIGN_KEY = _rsa_key()
_PUBLIC_PEM = (
    _SIGNING_KEY.public_key()
    .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    .decode()
)


def build_token(
    sub: str = "user_test",
    org_id: str | None = "org_test",
    foreign_key: bool = False,
    **claims,
) -> str:
    now = int(time.time())
    payload = {"sub": sub, "iss": ISSUER, "azp": AUTHORIZED_PARTY, "iat": now, "nbf": now - 5, "exp": now + 300}
    if org_id:
        payload["org_id"] = org_id
    payload.update(claims)
    key = _FOREIGN_KEY if foreign_key else _SIGNING_KEY
    return jwt.encode(payload, key, algorithm="RS256")


@pytest.fixture(autouse=True)
def _isolated_settings(tmp_path, monkeypatch):
    """Each test gets its own data dir, test auth keys and no heavy services."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ENABLE_SECUREBERT", "0")
    monkeypatch.setenv("CLERK_JWT_KEY", _PUBLIC_PEM)
    monkeypatch.setenv("CLERK_ISSUER", ISSUER)
    monkeypatch.setenv("CLERK_AUTHORIZED_PARTIES", AUTHORIZED_PARTY)
    monkeypatch.setenv("CORS_ORIGINS", "http://localhost:3000")
    monkeypatch.setenv("DATA_ENCRYPTION_KEY", "Zm9yLXRlc3RzLW9ubHktMzItYnl0ZXMta2V5LTAwMDA=")
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "1000")
    monkeypatch.setenv("ENABLE_DENSE", "0")  # no model downloads in unit tests
    monkeypatch.setenv("ENABLE_RERANK", "0")
    monkeypatch.setenv("ENABLE_CHAT_LLM", "0")  # no model downloads; chat streams extractive answers
    monkeypatch.setenv("ENABLE_INJECTION_CLASSIFIER", "0")  # heuristics only: no model download
    monkeypatch.setenv("ENABLE_LLM_GRADER", "0")
    monkeypatch.setenv("ENABLE_NLI", "0")
    for var in (
        "DATABASE_URL",
        "REDIS_URL",
        "AUTH_DISABLED",
        "DEMO_MODE",
        "SYNC_UPLOADS",
        "MAX_UPLOAD_MB",
        "NEO4J_URI",
        "ENABLE_TRACING",
        "METRICS_TOKEN",
    ):
        monkeypatch.delenv(var, raising=False)
    _reset_caches()
    yield
    _reset_caches()


def _reset_caches():
    from app.config import get_settings
    from app.services import adaptive, controls, coverage, graph, knowledge, securebert
    from app.services.grading import local_llm
    from app.services.retrieval import models

    get_settings.cache_clear()
    securebert.load_model.cache_clear()
    knowledge.reset()
    controls.reset()
    coverage.reset()
    adaptive.reset()
    graph.reset()
    from app.services.risk import fair, vulns

    fair.reset()
    vulns.reset()
    from app.services import plan

    plan.reset()
    from app.services import contradictions

    contradictions.reset()
    from app.services import generation

    generation.reset()
    from app.services import verification

    verification.reset()
    from app.services import intel

    intel.reset()
    from app.services import vendors

    vendors.reset()
    from app.services import jobs

    jobs.reset()
    from app import telemetry

    telemetry.reset()
    models.reset()
    local_llm.reset()
    try:
        from app import auth, db, ratelimit

        auth.reset()
        db.reset()
        ratelimit.reset()
    except ImportError:  # modules introduced with the security feature
        pass


@pytest.fixture
def make_token():
    return build_token


@pytest.fixture
def make_client():
    from app.main import create_app

    def _make(**token_kwargs) -> TestClient:
        c = TestClient(create_app())
        c.headers["Authorization"] = f"Bearer {build_token(**token_kwargs)}"
        return c

    return _make


@pytest.fixture
def client(make_client):
    return make_client()


@pytest.fixture
def anon_client():
    from app.main import create_app

    return TestClient(create_app())


def make_pdf(text: str) -> bytes:
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=11)
    pdf.multi_cell(0, 6, text)
    return bytes(pdf.output())


@pytest.fixture
def pdf_bytes():
    return make_pdf


@pytest.fixture
def pdf_file(pdf_bytes):
    def _make(text: str, name: str = "policy.pdf"):
        return {"pdf": (name, io.BytesIO(pdf_bytes(text)), "application/pdf")}

    return _make
