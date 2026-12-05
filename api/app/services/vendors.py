"""Third-party (vendor) risk assessments (feature 14).

* The organisation adds a vendor, rates how critical it is, and sends it a
  questionnaire through a link (``/vendor-portal/<token>``). The vendor needs no
  account; the token is random, stored only as a hash, and expires.
* Questionnaires come from Cyber.AI's own control library (mapped to ISO 27001,
  NIST CSF, CIS and SOC 2): ``full`` (all controls) or ``lite`` (one per domain).
  Proprietary questionnaires (SIG, CAIQ) are not redistributed; a vendor's own
  completed SIG or CAIQ can be imported instead: each row is matched to the
  closest library control and graded.
* Answers are graded by the same engine as the organisation's own assessment.
  Grades below the confidence threshold are marked for review; a reviewer can
  override any grade.
* Vendor risk = criticality x the share of the questionnaire not in place.
"""

from __future__ import annotations

import csv
import hashlib
import io
import secrets
from datetime import UTC, datetime, timedelta
from statistics import median

from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.services import controls, crypto, grading

CREDIT = {"yes": 1.0, "partial": 0.5}
CRITICALITY = {"low": 1, "medium": 2, "high": 3}
LINK_DAYS = 30
MAX_IMPORT_ROWS = 2000


class NotFound(KeyError):
    pass


class LinkInvalid(PermissionError):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(d: datetime | None) -> datetime | None:
    return d if d is None or d.tzinfo else d.replace(tzinfo=UTC)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ---------------------------------------------------------------- questionnaires


def questionnaire(kind: str) -> list[dict]:
    """Questions for a questionnaire kind: ``full`` or ``lite`` (the most widely mapped control per domain)."""
    library = controls.controls()
    if kind == "full":
        chosen = library
    elif kind == "lite":
        best: dict[str, dict] = {}
        for c in library:
            refs = sum(len(v) for v in c.get("mappings", {}).values())
            if c["domain"] not in best or refs > best[c["domain"]]["_refs"]:
                best[c["domain"]] = {**c, "_refs": refs}
        chosen = sorted(best.values(), key=lambda c: c["id"])
    else:
        raise ValueError(f"unknown questionnaire: {kind}")
    return [{"control_id": c["id"], "domain": c["domain"], "question": c["question"]} for c in chosen]


# ---------------------------------------------------------------- vendors


def create_vendor(tenant_id: str, name: str, criticality: str, contact: str | None) -> dict:
    from app.models import Vendor

    if criticality not in CRITICALITY:
        raise ValueError("criticality must be low, medium or high")
    with session_scope() as session:
        v = Vendor(
            tenant_id=tenant_id,
            name=name.strip(),
            criticality=criticality,
            contact_encrypted=crypto.encrypt(contact.encode()) if contact else None,
        )
        session.add(v)
        session.flush()
        return {"id": v.id, "name": v.name, "criticality": v.criticality}


def _vendor(session, tenant_id: str, vendor_id: int):
    from app.models import Vendor

    v = session.get(Vendor, vendor_id)
    if v is None or v.tenant_id != tenant_id:
        raise NotFound(vendor_id)
    return v


def _score(answers) -> float | None:
    labels = [a.reviewer_label or a.label for a in answers]
    return sum(CREDIT.get(label, 0.0) for label in labels) / len(labels) if labels else None


def risk_rating(criticality: str, score: float | None) -> str | None:
    if score is None:
        return None
    exposure = CRITICALITY[criticality] * (1 - score)  # 0 .. 3
    return "high" if exposure >= 1.2 else "medium" if exposure >= 0.5 else "low"


def _assessment_dict(a, answers) -> dict:
    score = _score(answers)
    return {
        "id": a.id,
        "questionnaire": a.questionnaire,
        "status": a.status,
        "sent_at": _aware(a.sent_at).isoformat(timespec="seconds"),
        "expires_at": _aware(a.expires_at).isoformat(timespec="seconds") if a.expires_at else None,
        "submitted_at": _aware(a.submitted_at).isoformat(timespec="seconds") if a.submitted_at else None,
        "answers": len(answers),
        "needs_review": sum(1 for x in answers if not x.auto and x.reviewer_label is None),
        "score": round(score, 3) if score is not None else None,
    }


def list_vendors(tenant_id: str) -> list[dict]:
    from app.models import Vendor, VendorAnswer, VendorAssessment

    out = []
    with session_scope() as session:
        vendors = session.scalars(select(Vendor).where(Vendor.tenant_id == tenant_id).order_by(Vendor.name)).all()
        for v in vendors:
            latest = session.scalars(
                select(VendorAssessment).where(VendorAssessment.vendor_id == v.id).order_by(VendorAssessment.id.desc())
            ).first()
            graded = session.scalars(
                select(VendorAssessment)
                .where(VendorAssessment.vendor_id == v.id, VendorAssessment.status == "submitted")
                .order_by(VendorAssessment.submitted_at.desc())
            ).first()
            answers = (
                session.scalars(select(VendorAnswer).where(VendorAnswer.assessment_id == graded.id)).all()
                if graded
                else []
            )
            score = _score(answers)
            out.append(
                {
                    "id": v.id,
                    "name": v.name,
                    "criticality": v.criticality,
                    "latest_status": latest.status if latest else None,
                    "score": round(score, 3) if score is not None else None,
                    "risk": risk_rating(v.criticality, score),
                    "assessed_at": _aware(graded.submitted_at).isoformat(timespec="seconds") if graded else None,
                }
            )
    order = {"high": 0, "medium": 1, "low": 2, None: 3}
    return sorted(out, key=lambda v: (order[v["risk"]], v["name"].lower()))


def vendor_detail(tenant_id: str, vendor_id: int) -> dict:
    from app.models import VendorAnswer, VendorAssessment

    with session_scope() as session:
        v = _vendor(session, tenant_id, vendor_id)
        assessments = session.scalars(
            select(VendorAssessment).where(VendorAssessment.vendor_id == v.id).order_by(VendorAssessment.id.desc())
        ).all()
        out = []
        for a in assessments:
            answers = session.scalars(select(VendorAnswer).where(VendorAnswer.assessment_id == a.id)).all()
            item = _assessment_dict(a, answers)
            item["responses"] = [
                {
                    "control_id": x.control_id,
                    "question": controls.control(x.control_id)["question"],
                    "source_question": crypto.decrypt(x.source_question_encrypted).decode()
                    if x.source_question_encrypted
                    else None,
                    "answer": crypto.decrypt(x.answer_encrypted).decode(),
                    "label": x.reviewer_label or x.label,
                    "graded_label": x.label,
                    "confidence": x.confidence,
                    "method": x.method,
                    "auto": x.auto,
                    "reviewed": x.reviewer_label is not None,
                }
                for x in sorted(answers, key=lambda x: x.control_id)
            ]
            out.append(item)
        submitted = [a for a in out if a["status"] == "submitted"]
        score = submitted[0]["score"] if submitted else None
        return {
            "id": v.id,
            "name": v.name,
            "criticality": v.criticality,
            "contact": crypto.decrypt(v.contact_encrypted).decode() if v.contact_encrypted else None,
            "score": score,
            "risk": risk_rating(v.criticality, score),
            "assessments": out,
        }


# ---------------------------------------------------------------- links (vendor side)


def send(tenant_id: str, vendor_id: int, kind: str = "lite", days: int = LINK_DAYS) -> dict:
    """Create an assessment and its one-time link token (returned once, stored hashed)."""
    from app.models import VendorAssessment

    questionnaire(kind)  # validates kind
    token = secrets.token_urlsafe(32)
    with session_scope() as session:
        v = _vendor(session, tenant_id, vendor_id)
        a = VendorAssessment(
            tenant_id=tenant_id,
            vendor_id=v.id,
            questionnaire=kind,
            token_hash=_hash(token),
            status="sent",
            sent_at=_now(),
            expires_at=_now() + timedelta(days=days),
        )
        session.add(a)
        session.flush()
        return {"assessment_id": a.id, "token": token, "path": f"/vendor-portal/{token}", "expires_at": a.expires_at}


def _by_token(session, token: str, for_update: bool = False):
    from app.models import VendorAssessment

    a = session.scalars(select(VendorAssessment).where(VendorAssessment.token_hash == _hash(token))).first()
    if a is None or a.status == "revoked" or _aware(a.expires_at) < _now():
        raise LinkInvalid("link is invalid or has expired")
    if for_update and a.status == "submitted":
        raise LinkInvalid("this questionnaire has already been submitted")
    return a


def portal(token: str) -> dict:
    """What the vendor sees: who is asking, the questions and any saved draft."""
    from app.models import Vendor

    with session_scope() as session:
        a = _by_token(session, token)
        v = session.get(Vendor, a.vendor_id)
        if a.opened_at is None:
            a.opened_at = _now()
        draft = crypto.decrypt(a.draft_encrypted).decode() if a.draft_encrypted else "{}"
        import json

        return {
            "vendor": v.name,
            "status": a.status,
            "expires_at": _aware(a.expires_at).isoformat(timespec="seconds"),
            "questions": questionnaire(a.questionnaire),
            "draft": json.loads(draft),
        }


def save_draft(token: str, answers: dict[str, str]) -> None:
    import json

    with session_scope() as session:
        a = _by_token(session, token, for_update=True)
        allowed = {q["control_id"] for q in questionnaire(a.questionnaire)}
        clean = {k: v[:4000] for k, v in answers.items() if k in allowed and isinstance(v, str)}
        a.draft_encrypted = crypto.encrypt(json.dumps(clean).encode())
        a.status = "in_progress"


def _grade_into(session, a, rows: list[tuple[str, str, str | None]]) -> None:
    """Grade (control_id, answer, source question) rows into answers for assessment ``a``.

    Imported rows (with a source question) always need review: the question was
    matched to a control automatically, and the import-mapping evaluation shows
    roughly 4 in 10 matches land on a control the library does not map it to.
    """
    from app.models import VendorAnswer

    threshold = get_settings().grader_confidence_threshold
    for cid, text, source in rows:
        question = controls.control(cid)["question"]
        g = grading.grade(question, text)
        session.add(
            VendorAnswer(
                assessment_id=a.id,
                control_id=cid,
                answer_encrypted=crypto.encrypt(text.encode()),
                source_question_encrypted=crypto.encrypt(source.encode()) if source else None,
                label=g.label,
                confidence=g.confidence,
                method=g.method,
                auto=source is None and g.confidence >= threshold,
            )
        )


def submit(token: str, answers: dict[str, str]) -> dict:
    with session_scope() as session:
        a = _by_token(session, token, for_update=True)
        questions = questionnaire(a.questionnaire)
        rows = [
            (q["control_id"], answers[q["control_id"]].strip()[:4000], None)
            for q in questions
            if answers.get(q["control_id"], "").strip()
        ]
        missing = len(questions) - len(rows)
        if missing:
            raise ValueError(f"{missing} question(s) unanswered")
        _grade_into(session, a, rows)
        a.status, a.submitted_at, a.draft_encrypted = "submitted", _now(), None
        return {"submitted": True, "answers": len(rows)}


# ---------------------------------------------------------------- import a completed SIG / CAIQ


def parse_rows(raw: bytes, filename: str) -> list[tuple[str, str]]:
    """(question, answer) rows from a CSV or XLSX; answer = answer column plus any notes / comments column."""
    name = filename.lower()
    if name.endswith(".xlsx"):
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        table = [
            [("" if c is None else str(c)) for c in row]
            for ws in wb.worksheets
            for row in ws.iter_rows(values_only=True)
        ]
    elif name.endswith(".csv"):
        table = list(csv.reader(io.StringIO(raw.decode("utf-8-sig", errors="replace"))))
    else:
        raise ValueError("upload a .csv or .xlsx file")
    rows, cols = [], None
    for row in table:
        cells = [c.strip() for c in row]
        lowered = [c.lower() for c in cells]
        header_q = [i for i, c in enumerate(lowered) if "question" in c and "id" not in c.split()]
        header_a = [
            i
            for i, c in enumerate(lowered)
            if c.startswith("answer") or "response" in c or c in ("yes/no", "csp caiq answer")
        ]
        if header_q and header_a:  # a header row (each sheet may have its own)
            notes = [
                i for i, c in enumerate(lowered) if any(w in c for w in ("note", "comment", "explanation", "detail"))
            ]
            cols = (header_q[0], header_a[0], notes)
            continue
        if cols is None:
            continue
        q_i, a_i, n_i = cols
        if max([q_i, a_i, *n_i]) >= len(cells):
            continue
        q, ans = cells[q_i], " ".join([cells[a_i], *(cells[i] for i in n_i)]).strip()
        if len(q) > 10 and ans:
            rows.append((q[:1000], ans[:4000]))
        if len(rows) >= MAX_IMPORT_ROWS:
            break
    if not rows:
        raise ValueError("no question / answer columns found")
    return rows


_control_index = None


# Minimum match score per retrieval mode, set from the import-mapping evaluation
# (eval/reports/vendors.md). Scores are on different scales: BM25 is unbounded,
# the reranker returns a logit.
MIN_MATCH_SCORE = {"bm25": 5.0, "hybrid": 0.02, "hybrid_rerank": -6.0}


def map_question(question: str, min_score: float | None = None, mode: str | None = None) -> tuple[str | None, float]:
    """Closest library control for a questionnaire question.

    Uses the same retrieval mode as document search: the cross-encoder reranker
    over hybrid candidates when dense models are enabled, else BM25.
    """
    global _control_index
    from app.services.knowledge import default_mode
    from app.services.retrieval import HybridIndex
    from app.services.retrieval.chunking import Chunk

    mode = mode or default_mode()
    if min_score is None:
        min_score = MIN_MATCH_SCORE[mode]
    dense = mode != "bm25"
    if _control_index is None or _control_index[0] != dense:
        chunks = []
        for c in controls.controls():
            text = " ".join([c["title"], c["question"]])
            chunks.append(Chunk(id=c["id"], doc_id=c["id"], text=text, start=0, end=len(text)))
        _control_index = (dense, HybridIndex(chunks, dense=dense))
    hits = _control_index[1].search(question, k=1, mode=mode, candidates=20)
    if not hits or hits[0].score <= min_score:
        return None, 0.0
    return hits[0].chunk.id, float(hits[0].score)


def import_responses(tenant_id: str, vendor_id: int, raw: bytes, filename: str, min_score: float | None = None) -> dict:
    """Grade a vendor's own completed questionnaire. The first row per control (best match) is kept."""
    from app.models import VendorAssessment

    rows = parse_rows(raw, filename)
    best: dict[str, tuple[float, str, str]] = {}
    unmapped = 0
    for q, ans in rows:
        cid, score = map_question(q, min_score)
        if cid is None:
            unmapped += 1
            continue
        if cid not in best or score > best[cid][0]:
            best[cid] = (score, ans, q)
    with session_scope() as session:
        v = _vendor(session, tenant_id, vendor_id)
        a = VendorAssessment(
            tenant_id=tenant_id,
            vendor_id=v.id,
            questionnaire="import",
            token_hash=_hash(secrets.token_urlsafe(32)),
            status="submitted",
            sent_at=_now(),
            submitted_at=_now(),
        )
        session.add(a)
        session.flush()
        _grade_into(session, a, [(cid, ans, q) for cid, (_, ans, q) in best.items()])
        return {"assessment_id": a.id, "rows": len(rows), "mapped_controls": len(best), "unmapped_rows": unmapped}


# ---------------------------------------------------------------- review and metrics


def review(tenant_id: str, assessment_id: int, control_id: str, label: str) -> None:
    from app.models import VendorAnswer, VendorAssessment

    if label not in grading.LABELS:
        raise ValueError(f"label must be one of {sorted(grading.LABELS)}")
    with session_scope() as session:
        a = session.get(VendorAssessment, assessment_id)
        if a is None or a.tenant_id != tenant_id:
            raise NotFound(assessment_id)
        x = session.scalars(
            select(VendorAnswer).where(VendorAnswer.assessment_id == a.id, VendorAnswer.control_id == control_id)
        ).first()
        if x is None:
            raise NotFound(control_id)
        x.reviewer_label, x.reviewed_at = label, _now()


def revoke(tenant_id: str, assessment_id: int) -> None:
    from app.models import VendorAssessment

    with session_scope() as session:
        a = session.get(VendorAssessment, assessment_id)
        if a is None or a.tenant_id != tenant_id:
            raise NotFound(assessment_id)
        if a.status != "submitted":
            a.status = "revoked"


def metrics(tenant_id: str) -> dict:
    """Vendors assessed, questionnaire turnaround and the share of answers graded without review."""
    from app.models import Vendor, VendorAnswer, VendorAssessment

    with session_scope() as session:
        vendors = session.scalars(select(Vendor).where(Vendor.tenant_id == tenant_id)).all()
        assessments = session.scalars(select(VendorAssessment).where(VendorAssessment.tenant_id == tenant_id)).all()
        submitted = [a for a in assessments if a.status == "submitted"]
        linked = [a for a in submitted if a.questionnaire != "import"]
        turnaround = [(_aware(a.submitted_at) - _aware(a.sent_at)).total_seconds() / 86400 for a in linked]
        ids = [a.id for a in submitted]
        answers = session.scalars(select(VendorAnswer).where(VendorAnswer.assessment_id.in_(ids))).all() if ids else []
        reviewed = [x for x in answers if x.reviewer_label is not None]
        return {
            "vendors": len(vendors),
            "vendors_assessed": len({a.vendor_id for a in submitted}),
            "questionnaires_sent": sum(a.questionnaire != "import" for a in assessments),
            "questionnaires_returned": len(linked),
            "imports": sum(a.questionnaire == "import" for a in submitted),
            "turnaround_days_median": round(median(turnaround), 2) if turnaround else None,
            "answers_graded": len(answers),
            "graded_automatically": round(sum(x.auto for x in answers) / len(answers), 4) if answers else None,
            "reviewer_overrides": sum(x.reviewer_label != x.label for x in reviewed),
            "reviewer_agreement": round(sum(x.reviewer_label == x.label for x in reviewed) / len(reviewed), 4)
            if reviewed
            else None,
        }


def reset() -> None:
    global _control_index
    _control_index = None
