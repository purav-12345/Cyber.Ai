"""Human review and explanations (feature 17).

Every AI grade is shown with its reasoning (the cues the grader matched), its
confidence, the method that produced it, and supporting passages from the
organisation's documents. Grades below the grader's confidence threshold are
queued for review first.

An analyst accepts a grade or overrides it with a comment. An override is
recorded as a new answer (method ``reviewer``), so scores use the analyst's
label, while the AI's label stays on record. Every decision is a labelled
example. ``labelled_examples`` exports them in the evaluation set's answer
format (feature 25).
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app import telemetry
from app.config import get_settings
from app.db import session_scope
from app.services import controls, crypto
from app.services.grading import LABELS
from app.services.grading.rules import Grade

REVIEWER_METHOD = "reviewer"


class NotFound(LookupError):
    pass


class Conflict(ValueError):
    pass


def _latest(session, tenant_id: str) -> dict:
    from sqlalchemy import func

    from app.models import ControlResponse

    newest = (
        select(ControlResponse.control_id, func.max(ControlResponse.id).label("max_id"))
        .where(ControlResponse.tenant_id == tenant_id)
        .group_by(ControlResponse.control_id)
        .subquery()
    )
    rows = session.scalars(select(ControlResponse).join(newest, ControlResponse.id == newest.c.max_id)).all()
    return {r.control_id: r for r in rows}


def explanations(tenant_id: str, evidence: bool = True) -> list[dict]:
    """The latest grade per answered control with its reasoning, confidence, evidence and review state."""
    from app.models import ResponseExplanation, ReviewDecision
    from app.services import knowledge

    threshold = get_settings().grader_confidence_threshold
    with session_scope() as session:
        latest = _latest(session, tenant_id)
        ids = [r.id for r in latest.values()]
        cues = {
            e.response_id: json.loads(e.cues_json)
            for e in session.scalars(select(ResponseExplanation).where(ResponseExplanation.response_id.in_(ids)))
        }
        decisions = {
            d.control_id: d
            for d in session.scalars(
                select(ReviewDecision).where(ReviewDecision.tenant_id == tenant_id).order_by(ReviewDecision.id)
            )
        }
        rows = []
        for cid, r in latest.items():
            d = decisions.get(cid)
            reviewed = r.method == REVIEWER_METHOD or (d is not None and d.response_id == r.id)
            rows.append(
                {
                    "control_id": cid,
                    "response_id": r.id,
                    "answer": crypto.decrypt(r.answer_encrypted).decode(),
                    "label": r.label,
                    "confidence": r.confidence,
                    "method": r.method,
                    "reasoning": cues.get(r.id, []),
                    "reviewed": reviewed,
                    "review": {
                        "decision": d.decision,
                        "ai_label": d.ai_label,
                        "reviewer": d.reviewer,
                        "comment": crypto.decrypt(d.comment_encrypted).decode() if d.comment_encrypted else None,
                        "at": d.created_at.isoformat(),
                    }
                    if reviewed and d is not None
                    else None,
                    "needs_review": not reviewed and r.confidence < threshold,
                }
            )
    has_docs = evidence and bool(knowledge.list_documents(tenant_id))
    for row in rows:
        c = controls.control(row["control_id"])
        row["question"], row["title"] = c["question"], c["title"]
        row["evidence"] = (
            [
                {**h.chunk.citation(), "score": round(h.score, 3)}
                for h in knowledge.search(tenant_id, c["question"], k=2)
            ]
            if has_docs
            else []
        )
    # low confidence first, so the queue starts with what most likely needs a human
    return sorted(rows, key=lambda x: (x["reviewed"], not x["needs_review"], x["confidence"], x["control_id"]))


def decide(
    tenant_id: str, reviewer: str, control_id: str, decision: str, label: str | None, comment: str | None
) -> dict:
    from app.models import ReviewDecision

    if decision not in ("accepted", "overridden"):
        raise ValueError("decision must be 'accepted' or 'overridden'")
    if decision == "overridden" and label not in LABELS:
        raise ValueError(f"an override needs a label: one of {sorted(LABELS)}")
    with session_scope() as session:
        r = _latest(session, tenant_id).get(control_id)
        if r is None:
            raise NotFound(control_id)
        if r.method == REVIEWER_METHOD:
            raise Conflict("this grade was set by a reviewer; answer the question again to get a new AI grade")
        if decision == "overridden" and label == r.label:
            decision = "accepted"  # choosing the AI's own label is an acceptance
        answer = crypto.decrypt(r.answer_encrypted).decode()
        final = label if decision == "overridden" else r.label
        session.add(
            ReviewDecision(
                tenant_id=tenant_id,
                control_id=control_id,
                response_id=r.id,
                reviewer=reviewer,
                decision=decision,
                ai_label=r.label,
                ai_confidence=r.confidence,
                final_label=final,
                comment_encrypted=crypto.encrypt(comment.encode()) if comment else None,
            )
        )
        ai = {"label": r.label, "confidence": r.confidence}
        model = _model_of(session, r)
    # Per-model override counts for Prometheus (feature 29): a rising override rate is the live signal
    # that a grader has got worse or that answers have drifted away from what it was evaluated on.
    telemetry.REVIEW_DECISIONS.labels(model=model, ai_label=ai["label"], decision=decision).inc()
    if decision == "overridden":
        controls.record_response(
            tenant_id,
            control_id,
            answer,
            Grade(label=final, maturity=None, confidence=1.0, method=REVIEWER_METHOD),
            author=reviewer,
        )
    return {"control_id": control_id, "decision": decision, "ai": ai, "label": final}


def _model_of(session, response) -> str:
    """The model that produced a grade: its provenance row, else its method (rules, injection_guard...)."""
    from app.models import GradeProvenance

    p = session.get(GradeProvenance, response.id)
    return p.model if p is not None else response.method


def labelled_examples(tenant_id: str) -> list[dict]:
    """Every review decision as an evaluation example (the answers file format of eval/data/answers)."""
    from app.models import ControlResponse, ReviewDecision

    out = []
    with session_scope() as session:
        rows = session.execute(
            select(ReviewDecision, ControlResponse)
            .join(ControlResponse, ControlResponse.id == ReviewDecision.response_id)
            .where(ReviewDecision.tenant_id == tenant_id)
            .order_by(ReviewDecision.id)
        ).all()
        for d, r in rows:
            c = controls.control(d.control_id)
            out.append(
                {
                    "id": f"review-{d.id}",
                    "category": "reviewed",
                    "control_id": d.control_id,
                    "domain": c["domain"],
                    "question": c["question"],
                    "answer": crypto.decrypt(r.answer_encrypted).decode(),
                    "label": d.final_label,
                    "maturity": None,
                    "needs_follow_up": d.final_label != "yes",
                    "ai_label": d.ai_label,
                    "ai_confidence": d.ai_confidence,
                    "decision": d.decision,
                }
            )
    return out


def metrics(tenant_id: str, weeks: int = 12) -> dict:
    """Override rate (overall and per week, to see it fall), acceptance rate, labelled examples."""
    from app.models import ControlResponse, ReviewDecision

    with session_scope() as session:
        ds = session.scalars(select(ReviewDecision).where(ReviewDecision.tenant_id == tenant_id)).all()
        latest = list(_latest(session, tenant_id).values())
        by_model: dict[str, list[str]] = defaultdict(list)
        for d in ds:
            r = session.get(ControlResponse, d.response_id)
            by_model[_model_of(session, r) if r is not None else "unknown"].append(d.decision)
    threshold = get_settings().grader_confidence_threshold
    ai = [r for r in latest if r.method != REVIEWER_METHOD]
    reviewed_ids = {d.response_id for d in ds}
    low = [r for r in ai if r.confidence < threshold]
    now = datetime.now(UTC)
    by_week: dict[int, list[str]] = defaultdict(list)
    for d in ds:
        created = d.created_at if d.created_at.tzinfo else d.created_at.replace(tzinfo=UTC)
        age = (now - created) // timedelta(weeks=1)
        if age < weeks:
            by_week[age].append(d.decision)
    overridden = sum(d.decision == "overridden" for d in ds)
    return {
        "decisions": len(ds),
        "accepted": len(ds) - overridden,
        "overridden": overridden,
        "acceptance_rate": round((len(ds) - overridden) / len(ds), 3) if ds else None,
        "override_rate": round(overridden / len(ds), 3) if ds else None,
        "override_rate_by_week": [
            {
                "weeks_ago": w,
                "decisions": len(by_week[w]),
                "override_rate": round(by_week[w].count("overridden") / len(by_week[w]), 3),
            }
            for w in sorted(by_week, reverse=True)
        ],
        "override_rate_by_model": {
            m: {
                "decisions": len(v),
                "overridden": v.count("overridden"),
                "override_rate": round(v.count("overridden") / len(v), 3),
            }
            for m, v in sorted(by_model.items())
        },
        "labelled_examples": len(ds),
        "low_confidence_grades": len(low),
        "low_confidence_reviewed": sum(r.id in reviewed_ids for r in low),
    }
