"""Fixed-window rate limiting per tenant user (Redis when configured, else memory)."""

from __future__ import annotations

import threading
import time
from functools import lru_cache

from fastapi import Depends, HTTPException, Request, status

from app.auth import Principal, require_principal
from app.config import get_settings

WINDOW_SECONDS = 60


class _MemoryCounter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counts: dict[str, int] = {}

    def incr(self, key: str) -> int:
        with self._lock:
            # Drop windows that have ended so memory stays bounded.
            current = key.rsplit(":", 1)[-1]
            for k in [k for k in self._counts if k.rsplit(":", 1)[-1] != current]:
                del self._counts[k]
            self._counts[key] = self._counts.get(key, 0) + 1
            return self._counts[key]


class _RedisCounter:
    def __init__(self, url: str) -> None:
        import redis

        self._redis = redis.Redis.from_url(url, socket_timeout=2)

    def incr(self, key: str) -> int:
        pipe = self._redis.pipeline()
        pipe.incr(key)
        pipe.expire(key, WINDOW_SECONDS * 2)
        return int(pipe.execute()[0])


@lru_cache(maxsize=1)
def _counter():
    url = get_settings().redis_url
    return _RedisCounter(url) if url else _MemoryCounter()


def reset() -> None:
    _counter.cache_clear()


async def rate_limit(request: Request, principal: Principal = Depends(require_principal)) -> Principal:
    """Dependency: authenticate, then allow ``RATE_LIMIT_PER_MINUTE`` requests per user."""
    check(f"{principal.tenant_key}:{principal.user_id}")
    return principal


async def rate_limit_anonymous(request: Request) -> None:
    """Dependency for unauthenticated endpoints (vendor links): limit per client address."""
    check(f"anon:{request.client.host if request.client else 'unknown'}")


def check(subject: str) -> None:
    limit = get_settings().rate_limit_per_minute
    window = int(time.time() // WINDOW_SECONDS)
    key = f"rl:{subject}:{window}"
    try:
        count = _counter().incr(key)
    except Exception:  # pragma: no cover - Redis outage: fail open, but log
        import logging

        logging.getLogger(__name__).exception("Rate limiter unavailable")
        return
    if count > limit:
        retry_after = WINDOW_SECONDS - int(time.time()) % WINDOW_SECONDS
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded",
            headers={"Retry-After": str(retry_after)},
        )
