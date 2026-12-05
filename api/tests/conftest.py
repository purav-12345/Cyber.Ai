from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient
from fpdf import FPDF


@pytest.fixture(autouse=True)
def _isolated_settings(tmp_path, monkeypatch):
    """Each test gets its own data dir and no optional heavy services."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ENABLE_SECUREBERT", "0")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)
    from app.config import get_settings
    from app.services import securebert

    get_settings.cache_clear()
    securebert.load_model.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def client():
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
