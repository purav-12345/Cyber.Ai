"""Grade questionnaire answers: label, maturity, follow-up decision.

Two local graders, no external API:

* ``rules``: deterministic linguistic cues (negation, scope, plans, hedges,
  double negatives). Instant, always available, explains itself.
* ``local_llm``: a small instruction model run with llama.cpp on CPU, used
  for answers the rules are not confident about (plain descriptions, mixed
  statements). Optional: without it, the rules' answer is used.
"""

from __future__ import annotations

import logging

from app import telemetry
from app.config import get_settings
from app.services import injection
from app.services.grading import local_llm, rules
from app.services.grading.rules import LABELS, Grade

__all__ = ["LABELS", "Grade", "grade"]
logger = logging.getLogger(__name__)


@telemetry.traced("grade", lambda *a, strategy=None, **k: {"strategy": strategy or "default"})
def grade(question: str, answer: str, context: str | None = None, strategy: str | None = None) -> Grade:
    """Grade an answer.

    ``strategy``: ``rules``, ``llm`` or ``cascade`` (default: cascade when the
    local LLM grader is enabled, otherwise rules). In cascade mode the LLM is
    consulted only when the rules' confidence is below the configured threshold.
    """
    settings = get_settings()
    strategy = strategy or ("cascade" if settings.enable_llm_grader else "rules")
    first = rules.grade(question, answer)
    if strategy == "rules" or (strategy == "cascade" and first.confidence >= settings.grader_confidence_threshold):
        return first
    # Feature 22: an answer that tries to instruct the model never reaches it. The rules grade it, its
    # confidence is capped so it goes to human review, and the reason says why. A flagged policy excerpt
    # is withheld from the model.
    answer_verdict = injection.scan(answer)
    if answer_verdict.flagged:
        logger.warning("Possible prompt injection in an answer (%s); not sent to the LLM", answer_verdict.method)
        first.confidence = min(first.confidence, settings.grader_confidence_threshold - 0.01)
        first.cues = [*first.cues, "possible prompt injection: not graded by the AI model; needs human review"]
        return first
    if context:
        (context,), withheld = injection.guard_passages([context])
        if withheld:
            logger.warning("Possible prompt injection in a policy excerpt; withheld from the LLM")
    try:
        second = local_llm.grade(question, answer, context)
    except local_llm.LocalLLMUnavailable as exc:
        logger.warning("%s; using rule-based grade", exc)
        return first
    except local_llm.InvalidOutput as exc:
        logger.warning("Rejected the LLM grade (%s); using rule-based grade", exc)
        return first
    second.cues = [*second.cues, f"rules suggested {first.label} ({first.confidence:.2f})"]
    return second
