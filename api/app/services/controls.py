"""Control library mapped to several frameworks, graded responses and readiness.

One Cyber.AI control (e.g. "MFA for remote and privileged access") maps to the
requirements it helps satisfy in NIST CSF 2.0, ISO/IEC 27001:2022 Annex A, CIS
Controls v8 and SOC 2. A single answer therefore counts towards every framework
at once ("test once, comply many"), and readiness per framework is computed
from the latest graded answer for each control.
"""

from __future__ import annotations

import json
import threading
from functools import lru_cache
from pathlib import Path

from sqlalchemy import func, select

from app.db import session_scope
from app.models import Control, ControlMapping, ControlResponse, Framework, FrameworkRequirement
from app.services import crypto
from app.services.grading import Grade

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
FRAMEWORK_ORDER = ("nist_csf_2_0", "iso_27001_2022", "cis_v8", "soc2")
# Credit a control earns towards the requirements it maps to.
LABEL_SCORE = {"yes": 1.0, "partial": 0.5, "no": 0.0, "unknown": 0.0}
MET_THRESHOLD = 0.75  # a requirement counts as met at or above this score

_seed_lock = threading.Lock()
_seeded_engines: set[int] = set()


class UnknownControl(KeyError):
    pass


@lru_cache(maxsize=1)
def library() -> dict:
    return json.loads((DATA_DIR / "control_library.json").read_text())


@lru_cache(maxsize=1)
def catalogues() -> dict[str, dict]:
    return {fid: json.loads((DATA_DIR / "frameworks" / f"{fid}.json").read_text()) for fid in FRAMEWORK_ORDER}


def ensure_seeded() -> None:
    """Load the library into the database once per engine (idempotent upsert)."""
    from app.db import get_engine

    key = id(get_engine())
    if key in _seeded_engines:
        return
    with _seed_lock:
        if key in _seeded_engines:
            return
        with session_scope() as session:
            for fid, cat in catalogues().items():
                session.merge(
                    Framework(
                        id=fid,
                        name=cat["framework"],
                        unit=cat["unit"],
                        url=cat["url"],
                        source_note=cat["source_note"][:500],
                    )
                )
                for i, req in enumerate(cat["requirements"]):
                    session.merge(
                        FrameworkRequirement(
                            id=f"{fid}:{req['id']}",
                            framework_id=fid,
                            ref=req["id"],
                            title=req["title"][:500],
                            group=req["group"][:200],
                            ordinal=i,
                        )
                    )
            session.flush()
            existing = {(m.control_id, m.requirement_id) for m in session.scalars(select(ControlMapping))}
            for i, c in enumerate(library()["controls"]):
                session.merge(
                    Control(id=c["id"], domain=c["domain"], title=c["title"], question=c["question"], ordinal=i)
                )
                session.flush()
                for fid, refs in c["mappings"].items():
                    for ref in refs:
                        if (c["id"], f"{fid}:{ref}") not in existing:
                            session.add(ControlMapping(control_id=c["id"], requirement_id=f"{fid}:{ref}"))
        _seeded_engines.add(key)


def reset() -> None:
    _seeded_engines.clear()


def controls(framework: str | None = None) -> list[dict]:
    """Controls in questionnaire order, optionally only those that map to ``framework``."""
    items = library()["controls"]
    if framework:
        if framework not in FRAMEWORK_ORDER:
            raise KeyError(framework)
        items = [c for c in items if c["mappings"].get(framework)]
    return items


def control(control_id: str) -> dict:
    for c in library()["controls"]:
        if c["id"] == control_id:
            return c
    raise UnknownControl(control_id)


def framework_summaries() -> list[dict]:
    out = []
    for fid, cat in catalogues().items():
        covered = {ref for c in library()["controls"] for ref in c["mappings"].get(fid, [])}
        out.append(
            {
                "id": fid,
                "name": cat["framework"],
                "unit": cat["unit"],
                "requirements": len(cat["requirements"]),
                "covered_requirements": len(covered),
                "coverage": round(len(covered) / len(cat["requirements"]), 4),
                "controls": sum(1 for c in library()["controls"] if c["mappings"].get(fid)),
                "source_note": cat["source_note"],
            }
        )
    return out


def record_response(tenant_id: str, control_id: str, answer: str, grade: Grade, author: str | None = None) -> int:
    """Store a graded answer; returns the response id."""
    control(control_id)  # validates the id
    ensure_seeded()
    with session_scope() as session:
        row = ControlResponse(
            tenant_id=tenant_id,
            control_id=control_id,
            answer_encrypted=crypto.encrypt(answer.encode()),
            label=grade.label,
            maturity=grade.maturity,
            confidence=grade.confidence,
            method=grade.method,
        )
        session.add(row)
        session.flush()
        if grade.cues:
            from app.models import ResponseExplanation

            session.add(ResponseExplanation(response_id=row.id, cues_json=json.dumps(grade.cues)))
        if grade.model:
            from app.models import GradeProvenance

            session.add(GradeProvenance(response_id=row.id, model=grade.model))
        if author:
            from app.models import ResponseAuthor

            session.add(ResponseAuthor(response_id=row.id, user_id=author))
        return row.id


def latest_responses(tenant_id: str) -> dict[str, dict]:
    ensure_seeded()
    with session_scope() as session:
        newest = (
            select(ControlResponse.control_id, func.max(ControlResponse.id).label("max_id"))
            .where(ControlResponse.tenant_id == tenant_id)
            .group_by(ControlResponse.control_id)
            .subquery()
        )
        rows = session.scalars(select(ControlResponse).join(newest, ControlResponse.id == newest.c.max_id)).all()
        return {
            r.control_id: {
                "label": r.label,
                "maturity": r.maturity,
                "method": r.method,
                "answered_at": r.created_at.isoformat(),
            }
            for r in rows
        }


def latest_answers(tenant_id: str) -> dict[str, dict]:
    """The latest answer text (decrypted) and label per control, for checks that need the wording."""
    ensure_seeded()
    with session_scope() as session:
        newest = (
            select(ControlResponse.control_id, func.max(ControlResponse.id).label("max_id"))
            .where(ControlResponse.tenant_id == tenant_id)
            .group_by(ControlResponse.control_id)
            .subquery()
        )
        rows = session.scalars(select(ControlResponse).join(newest, ControlResponse.id == newest.c.max_id)).all()
        return {r.control_id: {"answer": crypto.decrypt(r.answer_encrypted).decode(), "label": r.label} for r in rows}


def readiness(tenant_id: str, responses: dict[str, dict] | None = None, detail: bool = False) -> list[dict]:
    """Readiness per framework from the latest graded answer for each control.

    For each requirement the library covers, its score is the mean credit of the
    controls mapped to it (yes = 1, partial = 0.5, no / unknown / unanswered = 0).
    ``readiness`` is the mean score over covered requirements; ``met`` counts
    requirements scoring at least 0.75. Requirements no control maps to are
    reported as ``not_covered`` rather than silently counted as met or failed.
    """
    responses = latest_responses(tenant_id) if responses is None else responses
    report = []
    for fid, cat in catalogues().items():
        req_controls: dict[str, list[str]] = {}
        for c in library()["controls"]:
            for ref in c["mappings"].get(fid, []):
                req_controls.setdefault(ref, []).append(c["id"])
        rows, scores = [], []
        for req in cat["requirements"]:
            mapped = req_controls.get(req["id"], [])
            if not mapped:
                if detail:
                    rows.append({"id": req["id"], "title": req["title"], "status": "not_covered", "controls": []})
                continue
            credits = [LABEL_SCORE.get(responses.get(cid, {}).get("label", "no"), 0.0) for cid in mapped]
            score = sum(credits) / len(credits)
            scores.append(score)
            answered = sum(cid in responses for cid in mapped)
            status = (
                "met"
                if score >= MET_THRESHOLD
                else "partial"
                if score > 0
                else ("not_met" if answered else "not_assessed")
            )
            if detail:
                rows.append(
                    {
                        "id": req["id"],
                        "title": req["title"],
                        "status": status,
                        "score": round(score, 3),
                        "controls": mapped,
                    }
                )
        covered = len(scores)
        assessed_controls = sum(1 for c in library()["controls"] if c["mappings"].get(fid) and c["id"] in responses)
        total_controls = sum(1 for c in library()["controls"] if c["mappings"].get(fid))
        entry = {
            "framework": fid,
            "name": cat["framework"],
            "readiness": round(sum(scores) / covered, 4) if covered else 0.0,
            "requirements": len(cat["requirements"]),
            "covered_requirements": covered,
            "met_requirements": sum(s >= MET_THRESHOLD for s in scores),
            "assessed_controls": assessed_controls,
            "total_controls": total_controls,
        }
        if detail:
            entry["requirement_status"] = rows
        report.append(entry)
    return report
