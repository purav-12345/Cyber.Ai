"""Collaboration: team roles, question owners, due dates and reminders (feature 18).

* **Team.** Everyone in the organisation's workspace (the Clerk organisation)
  becomes a member the first time they open the team page. The first member is
  the owner; owners and admins manage roles and assign questions. Roles:
  ``owner``, ``admin``, ``contributor`` (answers questions) and ``viewer``.
* **Assignments.** A control (or a whole domain, e.g. network questions to IT)
  is assigned to a member with an optional due date. An assignment is done once
  any answer to that control is recorded after it was assigned.
* **Reminders.** ``reminders`` lists the caller's open assignments that are
  overdue or due within ``REMINDER_DAYS``. They are shown in the app; no email
  is sent.
* **Metrics.** People per assessment (distinct authors of the current answers)
  and the time to finish an assessment (first to last current answer), split
  by whether questions were assigned.
"""

from __future__ import annotations

import statistics
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select

from app.config import get_settings
from app.db import session_scope
from app.services import controls

ROLES = ("owner", "admin", "contributor", "viewer")
MANAGERS = ("owner", "admin")


class NotFound(LookupError):
    pass


class Forbidden(PermissionError):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime | None) -> datetime | None:
    return None if dt is None else (dt if dt.tzinfo else dt.replace(tzinfo=UTC))


def _member_dict(m) -> dict:
    return {"user_id": m.user_id, "name": m.display_name, "role": m.role, "joined_at": _aware(m.joined_at).isoformat()}


def join(tenant_id: str, user_id: str, display_name: str | None = None) -> dict:
    """Register the caller as a member (the workspace's first member becomes its owner)."""
    from app.models import TeamMember

    with session_scope() as session:
        m = session.scalars(
            select(TeamMember).where(TeamMember.tenant_id == tenant_id, TeamMember.user_id == user_id)
        ).first()
        if m is None:
            first = session.scalar(select(func.count()).where(TeamMember.tenant_id == tenant_id)) == 0
            m = TeamMember(
                tenant_id=tenant_id,
                user_id=user_id,
                display_name=(display_name or user_id)[:120],
                role="owner" if first else "contributor",
            )
            session.add(m)
            session.flush()
        elif display_name and display_name != m.display_name:
            m.display_name = display_name[:120]
        return _member_dict(m)


def members(tenant_id: str) -> list[dict]:
    from app.models import TeamMember

    with session_scope() as session:
        rows = session.scalars(select(TeamMember).where(TeamMember.tenant_id == tenant_id).order_by(TeamMember.id))
        return [_member_dict(m) for m in rows]


def _role(session, tenant_id: str, user_id: str) -> str | None:
    from app.models import TeamMember

    m = session.scalars(
        select(TeamMember).where(TeamMember.tenant_id == tenant_id, TeamMember.user_id == user_id)
    ).first()
    return m.role if m else None


def _require_manager(session, tenant_id: str, user_id: str) -> None:
    if _role(session, tenant_id, user_id) not in MANAGERS:
        raise Forbidden("only owners and admins can do this")


def set_role(tenant_id: str, actor: str, user_id: str, role: str) -> dict:
    from app.models import TeamMember

    if role not in ROLES:
        raise ValueError(f"role must be one of {list(ROLES)}")
    with session_scope() as session:
        _require_manager(session, tenant_id, actor)
        m = session.scalars(
            select(TeamMember).where(TeamMember.tenant_id == tenant_id, TeamMember.user_id == user_id)
        ).first()
        if m is None:
            raise NotFound(user_id)
        if role == "owner" and _role(session, tenant_id, actor) != "owner":
            raise Forbidden("only an owner can make someone an owner")
        if m.role == "owner" and role != "owner":
            owners = session.scalar(
                select(func.count()).where(TeamMember.tenant_id == tenant_id, TeamMember.role == "owner")
            )
            if owners <= 1:
                raise ValueError("a workspace needs at least one owner")
        m.role = role
        return _member_dict(m)


def assign(
    tenant_id: str,
    actor: str,
    assignee: str,
    control_ids: list[str] | None = None,
    domain: str | None = None,
    due: date | None = None,
    note: str | None = None,
) -> list[dict]:
    """Assign controls (or every control of a domain) to a member, replacing earlier open assignments."""
    from app.models import Assignment

    library = controls.controls()
    if domain:
        ids = [c["id"] for c in library if c["domain"] == domain]
        if not ids:
            raise ValueError(f"unknown domain {domain}")
    else:
        known = {c["id"] for c in library}
        ids = list(dict.fromkeys(control_ids or []))
        if not ids or any(cid not in known for cid in ids):
            raise ValueError("give a domain or known control ids")
    with session_scope() as session:
        _require_manager(session, tenant_id, actor)
        role = _role(session, tenant_id, assignee)
        if role is None:
            raise NotFound(assignee)
        if role == "viewer":
            raise ValueError("viewers cannot be assigned questions")
        for a in session.scalars(
            select(Assignment).where(
                Assignment.tenant_id == tenant_id, Assignment.control_id.in_(ids), Assignment.closed_at.is_(None)
            )
        ):
            a.closed_at = _now()  # superseded
        for cid in ids:
            session.add(
                Assignment(
                    tenant_id=tenant_id,
                    control_id=cid,
                    assignee=assignee,
                    assigned_by=actor,
                    due=due,
                    note=(note or "")[:500] or None,
                )
            )
    return [a for a in assignments(tenant_id) if a["control_id"] in ids]


def _answers_after(session, tenant_id: str) -> dict[str, datetime]:
    from app.models import ControlResponse

    rows = session.execute(
        select(ControlResponse.control_id, func.max(ControlResponse.created_at))
        .where(ControlResponse.tenant_id == tenant_id)
        .group_by(ControlResponse.control_id)
    ).all()
    return {cid: _aware(at) for cid, at in rows}


def assignments(tenant_id: str, assignee: str | None = None, include_closed: bool = False) -> list[dict]:
    from app.models import Assignment

    today = _now().date()
    with session_scope() as session:
        q = select(Assignment).where(Assignment.tenant_id == tenant_id)
        if assignee:
            q = q.where(Assignment.assignee == assignee)
        if not include_closed:
            q = q.where(Assignment.closed_at.is_(None))
        rows = session.scalars(q.order_by(Assignment.id)).all()
        last_answer = _answers_after(session, tenant_id)
        out = []
        for a in rows:
            answered_at = last_answer.get(a.control_id)
            done = answered_at is not None and answered_at >= _aware(a.created_at)
            c = controls.control(a.control_id)
            out.append(
                {
                    "id": a.id,
                    "control_id": a.control_id,
                    "question": c["question"],
                    "domain": c["domain"],
                    "assignee": a.assignee,
                    "assigned_by": a.assigned_by,
                    "assigned_at": _aware(a.created_at).isoformat(),
                    "due": a.due.isoformat() if a.due else None,
                    "note": a.note,
                    "status": "done" if done else ("overdue" if a.due and a.due < today else "open"),
                    "answered_at": answered_at.isoformat() if done else None,
                }
            )
        return out


def reminders(tenant_id: str, user_id: str) -> list[dict]:
    """The caller's open assignments that are overdue or due within REMINDER_DAYS."""
    horizon = _now().date() + timedelta(days=get_settings().reminder_days)
    return [
        a
        for a in assignments(tenant_id, assignee=user_id)
        if a["status"] != "done" and a["due"] and date.fromisoformat(a["due"]) <= horizon
    ]


def metrics(tenant_id: str) -> dict:
    """People per assessment and time to finish, with and without assigned questions."""
    from app.models import Assignment, ControlResponse, ResponseAuthor

    with session_scope() as session:
        newest = (
            select(ControlResponse.control_id, func.max(ControlResponse.id).label("max_id"))
            .where(ControlResponse.tenant_id == tenant_id)
            .group_by(ControlResponse.control_id)
            .subquery()
        )
        current = session.execute(
            select(ControlResponse, ResponseAuthor.user_id)
            .join(newest, ControlResponse.id == newest.c.max_id)
            .outerjoin(ResponseAuthor, ResponseAuthor.response_id == ControlResponse.id)
        ).all()
        assigned = set(session.scalars(select(Assignment.control_id).where(Assignment.tenant_id == tenant_id)))
        firsts = dict(
            session.execute(
                select(ControlResponse.control_id, func.min(ControlResponse.created_at))
                .where(ControlResponse.tenant_id == tenant_id)
                .group_by(ControlResponse.control_id)
            ).all()
        )
    authors = {u for _, u in current if u}
    times = [_aware(r.created_at) for r, _ in current]
    starts = [_aware(t) for t in firsts.values()]
    all_assignments = assignments(tenant_id, include_closed=True)
    done = [a for a in all_assignments if a["status"] == "done"]
    hours = [
        (datetime.fromisoformat(a["answered_at"]) - datetime.fromisoformat(a["assigned_at"])).total_seconds() / 3600
        for a in done
    ]
    return {
        "answered_controls": len(current),
        "people": len(authors),
        "answers_by_person": {u: sum(1 for _, a in current if a == u) for u in sorted(authors)},
        "assigned_controls": len(assigned),
        "assignments_open": sum(a["status"] in ("open", "overdue") for a in all_assignments),
        "assignments_overdue": sum(a["status"] == "overdue" for a in all_assignments),
        "assignment_hours_to_answer_median": round(statistics.median(hours), 1) if hours else None,
        "assessment_days": round((max(times) - min(starts)).total_seconds() / 86400, 2) if times else None,
        "with_assignments": bool(assigned),
    }
