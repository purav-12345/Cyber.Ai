"""Service metadata and health checks."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app import __version__
from app.auth import Principal
from app.config import get_settings
from app.ratelimit import rate_limit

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


@router.get("/health/performance")
def performance(principal: Principal = Depends(rate_limit)) -> dict:
    """Cache hit rates, parse-queue depth and this process's CPU time and memory (feature 23)."""
    import resource

    from app.services import jobs
    from app.services.retrieval import models

    usage = resource.getrusage(resource.RUSAGE_SELF)
    return {
        "caches": models.cache_stats(),
        "job_queue": jobs.queue_stats(),
        "process": {
            "cpu_seconds": round(usage.ru_utime + usage.ru_stime, 2),
            "max_rss_mb": round(usage.ru_maxrss / 1024),
        },
    }
