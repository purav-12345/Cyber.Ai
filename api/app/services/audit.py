"""Audit logging of API requests (who did what, when, with what result)."""

from __future__ import annotations

import logging

from sqlalchemy import select

from app.db import session_scope
from app.models import AuditEvent

logger = logging.getLogger("cyberai.audit")


def record(
    *,
    method: str,
    path: str,
    status_code: int,
    duration_ms: float,
    tenant_id: str | None,
    user_id: str | None,
    client_ip: str | None,
) -> None:
    """Persist one audit event. Never raises: auditing must not break requests."""
    try:
        with session_scope() as session:
            session.add(
                AuditEvent(
                    method=method,
                    path=path[:255],
                    status_code=status_code,
                    duration_ms=round(duration_ms, 2),
                    tenant_id=tenant_id,
                    user_id=user_id,
                    client_ip=client_ip,
                )
            )
    except Exception:  # pragma: no cover - database outage
        logger.exception("Failed to write audit event for %s %s", method, path)


def recent_events(limit: int = 100, tenant_id: str | None = None) -> list[dict]:
    with session_scope() as session:
        query = select(AuditEvent).order_by(AuditEvent.id.desc()).limit(limit)
        if tenant_id:
            query = query.where(AuditEvent.tenant_id == tenant_id)
        rows = session.scalars(query).all()
        return [
            {
                "created_at": r.created_at.isoformat(),
                "tenant_id": r.tenant_id,
                "user_id": r.user_id,
                "method": r.method,
                "path": r.path,
                "status_code": r.status_code,
                "duration_ms": r.duration_ms,
                "client_ip": r.client_ip,
            }
            for r in rows
        ]
