"""Shadow grading (feature 30): a challenger model grades the same answers, in the background.

When ``SHADOW_GRADER_MODEL_FILE`` (or ``SHADOW_GRADER_MODEL_PATH``) is set, every answer that the
production local model graded is also graded by the challenger, on its own llama.cpp context and
thread (``SHADOW_THREADS``, default 1). The challenger's grade is stored next to the production grade
and compared:

* agreement with production, as it happens (``cyberai_shadow_grades_total{agree}``);
* accuracy against reviewers: once a reviewer accepts or overrides the production grade, both models
  are scored against the reviewer's label (``GET /review/shadow``).

Users never see a shadow grade and never wait for one: the queue is bounded (``SHADOW_QUEUE_SIZE``) and
work that does not fit is dropped and counted rather than delaying requests. Switch models only when
the challenger is at least as accurate on reviewed answers.
"""

from __future__ import annotations

import logging
import random
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

from sqlalchemy import select

from app import telemetry
from app.config import get_settings
from app.db import session_scope
from app.services.grading.rules import Grade

logger = logging.getLogger(__name__)
_pending = 0
_pending_lock = threading.Lock()
_idle = threading.Condition(_pending_lock)


@lru_cache(maxsize=1)
def _executor() -> ThreadPoolExecutor:
    return ThreadPoolExecutor(max_workers=1, thread_name_prefix="shadow-grader")


def submit(response_id: int, question: str, answer: str, context: str | None, production: Grade) -> bool:
    """Queue a shadow grade for a stored production grade. Returns False when not queued."""
    global _pending
    settings = get_settings()
    if not settings.shadow_enabled or production.method != "local_llm":
        return False  # only grades the production model made: rules and guard grades are not model output
    if random.random() >= settings.shadow_sample_rate:  # noqa: S311  # nosec B311 - sampling, not security
        return False
    with _pending_lock:
        if _pending >= settings.shadow_queue_size:
            telemetry.SHADOW_DROPPED.inc()
            return False
        _pending += 1
    _executor().submit(_run, response_id, question, answer, context, production)
    return True


def _run(response_id: int, question: str, answer: str, context: str | None, production: Grade) -> None:
    global _pending
    from app.models import ShadowGrade
    from app.services.grading import local_llm

    try:
        started = time.perf_counter()
        try:
            g = local_llm.grade(question, answer, context, shadow=True)
        except (local_llm.LocalLLMUnavailable, local_llm.InvalidOutput) as exc:
            logger.warning("Shadow grade failed: %s", exc)
            telemetry.SHADOW_GRADES.labels(production.model, local_llm.model_name(shadow=True), "error").inc()
            return
        seconds = time.perf_counter() - started
        agree = "yes" if g.label == production.label else "no"
        telemetry.SHADOW_GRADES.labels(production.model, g.model, agree).inc()
        with session_scope() as session:
            session.merge(
                ShadowGrade(response_id=response_id, model=g.model, label=g.label, maturity=g.maturity, seconds=seconds)
            )
    except Exception:  # pragma: no cover - a background failure must never surface to users
        logger.exception("Shadow grading failed")
    finally:
        with _pending_lock:
            _pending -= 1
            _idle.notify_all()


def wait_idle(timeout: float | None = None) -> bool:
    """Block until queued shadow grades are done (tests and the evaluation)."""
    with _pending_lock:
        return _idle.wait_for(lambda: _pending == 0, timeout)


def report(tenant_id: str) -> dict:
    """Production vs challenger: agreement, and accuracy on answers a reviewer has decided."""
    from app.models import ControlResponse, GradeProvenance, ReviewDecision, ShadowGrade

    with session_scope() as session:
        rows = session.execute(
            select(ShadowGrade, ControlResponse, GradeProvenance)
            .join(ControlResponse, ControlResponse.id == ShadowGrade.response_id)
            .outerjoin(GradeProvenance, GradeProvenance.response_id == ShadowGrade.response_id)
            .where(ControlResponse.tenant_id == tenant_id)
        ).all()
        decided = {
            d.response_id: d.final_label
            for d in session.scalars(select(ReviewDecision).where(ReviewDecision.tenant_id == tenant_id))
        }
    pairs: dict[tuple[str, str], list] = {}
    for sg, resp, prov in rows:
        pairs.setdefault((prov.model if prov else resp.method, sg.model), []).append((resp.label, sg.label, resp.id))
    out = []
    for (prod_model, shadow_model), items in sorted(pairs.items()):
        reviewed = [(p, s, decided[i]) for p, s, i in items if i in decided]
        out.append(
            {
                "production_model": prod_model,
                "shadow_model": shadow_model,
                "graded": len(items),
                "agreement": round(sum(p == s for p, s, _ in items) / len(items), 4),
                "disagreements": dict(Counter(f"{p}->{s}" for p, s, _ in items if p != s)),
                "reviewed": len(reviewed),
                "production_accuracy": round(sum(p == f for p, _, f in reviewed) / len(reviewed), 4)
                if reviewed
                else None,
                "shadow_accuracy": round(sum(s == f for _, s, f in reviewed) / len(reviewed), 4) if reviewed else None,
            }
        )
    return {"enabled": get_settings().shadow_enabled, "comparisons": out}
