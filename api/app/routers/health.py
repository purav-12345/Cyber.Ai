"""Service metadata and health checks."""

from __future__ import annotations

import hmac
import logging

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app import __version__
from app.auth import Principal
from app.config import get_settings
from app.ratelimit import rate_limit

logger = logging.getLogger(__name__)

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
    from app import telemetry

    return {
        "stages": telemetry.stage_summary(),
        "caches": models.cache_stats(),
        "job_queue": jobs.queue_stats(),
        "process": {
            "cpu_seconds": round(usage.ru_utime + usage.ru_stime, 2),
            "max_rss_mb": round(usage.ru_maxrss / 1024),
        },
    }


@router.get("/metrics", include_in_schema=False)
def metrics(request: Request) -> Response:
    """Prometheus metrics (feature 26). Disabled unless METRICS_TOKEN is set; scrape with that bearer token."""
    from app import telemetry
    from app.services import jobs

    token = get_settings().metrics_token
    given = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    if not token:
        raise HTTPException(status_code=404)
    if not hmac.compare_digest(given.encode(), token.encode()):
        raise HTTPException(status_code=401, detail="Invalid metrics token")
    if get_settings().job_queue == "rq":
        try:
            jobs.queue_stats()  # refreshes the queue-depth gauges (feature 34)
        except Exception as exc:  # metrics must still be served when Redis is down
            logger.warning("Could not read the parse queue: %s", exc)
    return Response(telemetry.prometheus_text(), media_type="text/plain; version=0.0.4")
