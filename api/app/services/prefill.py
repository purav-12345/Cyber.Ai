"""Pre-fill questionnaire answers from the organisation's own policy documents.

For every control in the library:

1. retrieve the most relevant passages from the uploaded documents (hybrid
   search, feature 3);
2. if the best passage is not relevant enough, there is no evidence: the
   control is left for the user to answer;
3. otherwise grade the passage as if it were the answer (feature 5 grader:
   rules, local LLM for low-confidence cases) and attach it as a citation;
4. drafts that are both relevant and confidently graded are proposed for
   acceptance; the rest are shown as suggestions and still asked.

The user confirms drafts instead of typing every answer, and is only asked
about controls without clear evidence.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from app import telemetry
from app.config import get_settings
from app.services import controls, grading, knowledge
from app.services.retrieval import HybridIndex, SearchHit
from app.services.retrieval.bm25 import tokenize

STATUS_DRAFTED = "drafted"  # confident draft: accept or edit
STATUS_SUGGESTED = "suggested"  # evidence found but uncertain: user should answer, draft shown
STATUS_NO_EVIDENCE = "no_evidence"  # nothing relevant in the documents: user must answer


@dataclass
class Draft:
    control_id: str
    status: str
    label: str | None = None
    maturity: int | None = None
    confidence: float = 0.0
    relevance: float = 0.0
    method: str | None = None
    citations: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "control_id": self.control_id,
            "status": self.status,
            "label": self.label,
            "maturity": self.maturity,
            "confidence": round(self.confidence, 3),
            "relevance": round(self.relevance, 3),
            "method": self.method,
            "citations": self.citations,
        }


def _relevance(question: str, hit: SearchHit) -> tuple[float, str]:
    """Map the best available retrieval score to 0-1, and say which score it is.

    Cross-encoder scores are logits (sigmoid); dense scores are cosine
    similarities. BM25 scores are unbounded, so keyword-only deployments use
    the share of the question's content words that appear in the passage.
    The scales differ, so each source has its own threshold.
    """
    if "rerank" in hit.scores:
        return 1 / (1 + math.exp(-hit.scores["rerank"])), "rerank"
    if "dense" in hit.scores:
        return max(0.0, hit.scores["dense"]), "dense"
    terms = set(tokenize(question))
    return (len(terms & set(tokenize(hit.chunk.text))) / len(terms) if terms else 0.0), "keyword"


def relevance_thresholds() -> dict[str, float]:
    s = get_settings()
    return {"rerank": s.prefill_min_relevance, "dense": s.prefill_min_dense, "keyword": s.prefill_min_keyword}


def draft_control(
    control: dict,
    hits: list[SearchHit],
    min_relevance: float | dict[str, float],
    min_confidence: float,
    grade_strategy: str | None = None,
) -> Draft:
    if not hits:
        return Draft(control["id"], STATUS_NO_EVIDENCE)
    best = hits[0]
    relevance, source = _relevance(control["question"], best)
    threshold = min_relevance[source] if isinstance(min_relevance, dict) else min_relevance
    if relevance < threshold:
        return Draft(control["id"], STATUS_NO_EVIDENCE, relevance=relevance)
    result = grading.grade(control["question"], best.chunk.text, strategy=grade_strategy)
    confidence = result.confidence if result.label != "unknown" else 0.0
    status = STATUS_DRAFTED if confidence >= min_confidence and result.label != "unknown" else STATUS_SUGGESTED
    return Draft(
        control["id"],
        status,
        label=result.label,
        maturity=result.maturity,
        confidence=confidence,
        relevance=relevance,
        method=result.method,
        citations=[h.chunk.citation() for h in hits[:2]],
    )


@telemetry.traced("prefill")
def draft_from_index(
    index: HybridIndex,
    control_list: list[dict] | None = None,
    mode: str | None = None,
    k: int = 3,
    min_relevance: float | dict[str, float] | None = None,
    min_confidence: float | None = None,
    grade_strategy: str | None = None,
) -> list[Draft]:
    settings = get_settings()
    min_relevance = relevance_thresholds() if min_relevance is None else min_relevance
    min_confidence = settings.prefill_min_confidence if min_confidence is None else min_confidence
    mode = mode or knowledge.default_mode()
    drafts = []
    for c in control_list or controls.controls():
        hits = index.search(c["question"], k=k, mode=mode)
        drafts.append(draft_control(c, hits, min_relevance, min_confidence, grade_strategy))
    return drafts


def draft_for_tenant(tenant_id: str) -> list[Draft]:
    return draft_from_index(knowledge.get_index(tenant_id))


def summary(drafts: list[Draft]) -> dict:
    n = len(drafts)
    counts = {s: sum(d.status == s for d in drafts) for s in (STATUS_DRAFTED, STATUS_SUGGESTED, STATUS_NO_EVIDENCE)}
    return {
        "controls": n,
        **counts,
        "auto_answered_share": round(counts[STATUS_DRAFTED] / n, 4) if n else 0.0,
        "questions_to_ask": counts[STATUS_SUGGESTED] + counts[STATUS_NO_EVIDENCE],
    }
