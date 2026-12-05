"""Systems under evaluation.

A system implements any of:

* ``domain_gaps(text) -> set[str]``            domains predicted to be gaps
* ``grade(question, answer) -> dict``          at least ``needs_follow_up``; optionally ``label``, ``maturity``
* ``retrieve(doc, question, k) -> list[str]``  ranked passage ids from ``doc["passages"]``

New features register their systems in ``SYSTEMS`` so their numbers can be
compared with the baseline on the same data.
"""

from __future__ import annotations

import sys
from pathlib import Path

from cyberai_eval.controls import DOMAINS

API_DIR = Path(__file__).resolve().parents[2] / "api"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))


class CurrentSystem:
    """The behaviour of the API before the AI features (v0.2).

    * Gap detection: the ``/vulnerabilities/`` fallback reports which of the six
      corpus terms appear in a document. A domain counts as covered when one of
      its terms appears; domains without any term can never be covered.
    * Answer grading: ``/answer`` asks a follow-up only when the whole answer is
      one of ``no, not, none, never, nope, negative``.
    * Retrieval: follow-up generation passes no document passages to the LLM.
    """

    name = "current"
    description = "API v0.2 behaviour: 6-term keyword corpus, exact-match negative answers, no retrieval"
    questions_per_assessment = 16

    TERM_DOMAINS = {
        "firewall": "network_security",
        "intrusion": "network_security",
        "ddos": "network_security",
        "encryption": "data_security",
        "malware": "security_monitoring_and_logging",
        "phishing": "compliance",
    }

    def domain_gaps(self, text: str) -> set[str]:
        from app.services import text_analysis as ta

        hits = ta.extract_corpus_hits(text, ta.SECURITY_TERMS_CORPUS, top_n=len(ta.SECURITY_TERMS_CORPUS))
        covered = {self.TERM_DOMAINS[t] for t in hits if t in self.TERM_DOMAINS}
        return set(DOMAINS) - covered

    def grade(self, question: str, answer: str) -> dict:
        from app.routers.assessment import NEGATIVE_ANSWERS

        negative = answer.strip().lower() in NEGATIVE_ANSWERS
        return {"needs_follow_up": negative, "label": "no" if negative else "yes"}

    def retrieve(self, doc: dict, question: str, k: int) -> list[str]:
        return []


class FlagEverythingSystem:
    """Reference point: flags every domain as a gap and every answer for follow-up."""

    name = "flag-everything"
    description = "Trivial reference: every domain is a gap, every answer needs a follow-up"

    def domain_gaps(self, text: str) -> set[str]:
        return set(DOMAINS)

    def grade(self, question: str, answer: str) -> dict:
        return {"needs_follow_up": True}


SYSTEMS = {
    CurrentSystem.name: CurrentSystem,
    FlagEverythingSystem.name: FlagEverythingSystem,
}
