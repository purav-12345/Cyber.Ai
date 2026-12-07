"""Settings for the serverless demo (deploy/vercel-api): uploads parsed in the request, hosted Postgres URLs."""

from __future__ import annotations

from app.config import Settings, get_settings


def test_sync_uploads_parse_in_the_request(client, monkeypatch):
    """A background request is parsed at once, so no job has to be polled on another instance."""
    monkeypatch.setenv("SYNC_UPLOADS", "1")
    get_settings.cache_clear()
    r = client.post("/upload?background=true", files={"file": ("p.txt", b"Backups run nightly.", "text/plain")})
    assert r.status_code == 200
    assert "job" not in r.json() and r.json()["chunks"] >= 1
    assert [d["filename"] for d in client.get("/documents").json()["documents"]] == ["p.txt"]


def test_background_uploads_by_default(client):
    r = client.post("/upload?background=true", files={"file": ("p.txt", b"Backups run nightly.", "text/plain")})
    assert r.status_code == 202 and "job" in r.json()


def test_hosted_postgres_urls_use_psycopg(monkeypatch):
    for given in ("postgres://u:p@host/db?sslmode=require", "postgresql://u:p@host/db?sslmode=require"):
        monkeypatch.setenv("DATABASE_URL", given)
        assert Settings().sqlalchemy_url == "postgresql+psycopg://u:p@host/db?sslmode=require"
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@db:5432/cyberai")
    assert Settings().sqlalchemy_url == "postgresql+psycopg://u:p@db:5432/cyberai"
    monkeypatch.delenv("DATABASE_URL")
    assert Settings().sqlalchemy_url.startswith("sqlite:///")
