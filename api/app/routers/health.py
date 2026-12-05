"""Service metadata and health checks."""

from __future__ import annotations

from fastapi import APIRouter

from app import __version__
from app.config import get_settings

router = APIRouter(tags=["health"])


@router.get("/")
async def root() -> dict:
    return {"service": "cyber-ai-api", "version": __version__, "docs": "/docs"}


def _check_database(url: str) -> str:
    try:
        from sqlalchemy import create_engine, text

        engine = create_engine(url, pool_pre_ping=True)
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        engine.dispose()
        return "ok"
    except Exception as exc:  # pragma: no cover - depends on infra
        return f"error: {type(exc).__name__}"


def _check_redis(url: str) -> str:
    try:
        import redis

        redis.Redis.from_url(url, socket_timeout=2).ping()
        return "ok"
    except Exception as exc:  # pragma: no cover - depends on infra
        return f"error: {type(exc).__name__}"


@router.get("/health")
async def health() -> dict:
    settings = get_settings()
    checks = {"api": "ok"}
    if settings.database_url:
        checks["database"] = _check_database(settings.database_url)
    if settings.redis_url:
        checks["redis"] = _check_redis(settings.redis_url)
    status = "ok" if all(v == "ok" for v in checks.values()) else "degraded"
    return {"status": status, "checks": checks}
