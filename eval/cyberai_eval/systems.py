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

    NEGATIVE_ANSWERS = {"no", "not", "none", "never", "nope", "negative"}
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
        negative = answer.strip().lower() in self.NEGATIVE_ANSWERS  # the v0.2 rule, kept verbatim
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


class RetrievalSystem:
    """Feature 3: structure-aware chunking + BM25 / dense / hybrid (RRF) / reranked search.

    The document is chunked exactly as an upload would be; each returned chunk is
    mapped to the labelled passages it overlaps (largest overlap first), so a
    system is credited only for text it actually shows the user. Mean chunk
    length is reported alongside, so larger chunks cannot inflate recall unseen.
    """

    mode = "hybrid_rerank"

    def __init__(self) -> None:
        self._cache: dict[str, object] = {}
        self.chunk_lengths: list[int] = []

    def _index(self, doc: dict):
        from app.services.retrieval import HybridIndex, chunk_text

        index = self._cache.get(doc["doc_id"])
        if index is None:
            self._cache.clear()  # one document at a time keeps memory flat
            chunks = chunk_text(doc["text"], doc["doc_id"])
            self.chunk_lengths.extend(len(c.text) for c in chunks)
            index = HybridIndex(chunks, dense=self.mode != "bm25")
            self._cache[doc["doc_id"]] = index
        return index

    def retrieve(self, doc: dict, question: str, k: int) -> list[str]:
        hits = self._index(doc).search(question, k=k, mode=self.mode)
        ranked: list[str] = []
        for hit in hits:
            c = hit.chunk
            overlaps = sorted(
                (
                    (min(c.end, p["end"]) - max(c.start, p["start"]), p["id"])
                    for p in doc["passages"]
                    if min(c.end, p["end"]) > max(c.start, p["start"])
                ),
                reverse=True,
            )
            ranked.extend(pid for _, pid in overlaps if pid not in ranked)
        return ranked

    def stats(self) -> dict:
        n = len(self.chunk_lengths)
        return {"chunks": n, "mean_chunk_chars": sum(self.chunk_lengths) / n if n else 0.0}


class BM25System(RetrievalSystem):
    name = "bm25"
    description = "Feature 3: structure-aware chunks, BM25 keyword search"
    mode = "bm25"


class DenseSystem(RetrievalSystem):
    name = "dense"
    description = "Feature 3: structure-aware chunks, bge-small-en-v1.5 embeddings (local ONNX)"
    mode = "dense"


class HybridSystem(RetrievalSystem):
    name = "hybrid"
    description = "Feature 3: BM25 + dense fused with Reciprocal Rank Fusion (k=60)"
    mode = "hybrid"


class HybridRerankSystem(RetrievalSystem):
    name = "hybrid-rerank"
    description = "Feature 3: hybrid top-20 reranked by ms-marco-MiniLM-L-6-v2 cross-encoder (local ONNX)"
    mode = "hybrid_rerank"


class GraderSystem:
    """Feature 5: answer grading with local models (rules, local LLM, or the cascade)."""

    strategy = "rules"

    def grade(self, question: str, answer: str) -> dict:
        from app.services import grading

        return grading.grade(question, answer, strategy=self.strategy).to_dict()


class RulesGraderSystem(GraderSystem):
    name = "grader-rules"
    description = "Feature 5: deterministic linguistic grader (negation, scope, plans, hedges)"
    strategy = "rules"


class LLMGraderSystem(GraderSystem):
    name = "grader-llm"
    description = "Feature 5: local LLM grader only (llama.cpp, GGUF on CPU)"
    strategy = "llm"


class CascadeGraderSystem(GraderSystem):
    name = "grader-cascade"
    description = "Feature 5: rules, with the local LLM for low-confidence answers"
    strategy = "cascade"


class PrefillSystem:
    """Feature 2: draft every control's answer from the policy, ask only about the rest."""

    mode = "hybrid_rerank"
    strategy = "rules"
    min_relevance: float | None = None
    min_confidence: float | None = None

    def draft(self, doc: dict):
        from app.services import controls, prefill
        from app.services.retrieval import HybridIndex, chunk_text

        index = HybridIndex(chunk_text(doc["text"], doc["doc_id"]), dense=self.mode != "bm25")
        return prefill.draft_from_index(
            index,
            controls.controls(),
            mode=self.mode,
            min_relevance=self.min_relevance,
            min_confidence=self.min_confidence,
            grade_strategy=self.strategy,
        )


class PrefillBM25Rules(PrefillSystem):
    name = "prefill-bm25-rules"
    description = "Feature 2: BM25 evidence search + rules grader (no models; used in CI)"
    mode = "bm25"


class PrefillHybridRules(PrefillSystem):
    name = "prefill-hybrid-rules"
    description = "Feature 2: hybrid + rerank evidence search, rules grader"


class PrefillHybridCascade(PrefillSystem):
    name = "prefill-hybrid-cascade"
    description = "Feature 2: hybrid + rerank evidence search, rules + local LLM grader"
    strategy = "cascade"


class CoverageSystem:
    """Feature 6: domain gap detection from document coverage (see app/services/coverage.py)."""

    method = "semantic_graded"
    params: dict | None = None

    def domain_gaps(self, text: str) -> set[str]:
        from app.services import coverage

        return coverage.gaps(text, self.method, self.params)


class KeywordCoverageSystem(CoverageSystem):
    name = "coverage-keyword"
    description = "Feature 6 baseline: counts of the full ~240-term domain vocabulary (word-count fallback)"
    method = "keyword"


class SemanticCoverageSystem(CoverageSystem):
    name = "coverage-semantic"
    description = "Feature 6: sentences embedded and assigned to domains; too little evidence = gap"
    method = "semantic"


class SemanticGradedCoverageSystem(CoverageSystem):
    name = "coverage-semantic-graded"
    description = "Feature 6: semantic coverage, each sentence weighted by its rules grade (negation-aware)"
    method = "semantic_graded"


class HybridCoverageSystem(CoverageSystem):
    name = "coverage-hybrid"
    description = "Feature 6: keyword count + graded semantic evidence"
    method = "hybrid"


class SecureBERTMaskSystem:
    """The v0.2 SecureBERT masking pipeline, scored on domains.

    ``securebert.analyse`` masks corpus terms and returns the model's candidate
    terms. A domain counts as covered when a returned term (vulnerability or
    candidate) belongs to its vocabulary; every other domain is a gap. Uses the
    full ~240-term corpus rather than the six terms v0.2 shipped with.
    """

    name = "securebert-mask"
    description = "v0.2 SecureBERT masked-term prediction over the full corpus, terms mapped to domains"

    def __init__(self) -> None:
        import os

        os.environ["ENABLE_SECUREBERT"] = "1"
        from app.config import get_settings
        from app.services import coverage, securebert

        get_settings.cache_clear()
        securebert.load_model.cache_clear()
        if securebert.load_model() is None:
            raise RuntimeError("SecureBERT unavailable: install torch + transformers")
        self._term_domain = {}
        for domain in coverage.domains():
            for phrase in coverage.reference_phrases(domain):
                for word in phrase.lower().split():
                    self._term_domain.setdefault(word.strip("()"), domain)
                self._term_domain[phrase.lower().replace(" ", "")] = domain
        from kb import security_terms_corpus

        self.terms = sorted({" ".join(t.split()) for t in security_terms_corpus})

    def domain_gaps(self, text: str) -> set[str]:
        from app.services import securebert

        vulnerabilities, candidates = securebert.analyse(text, self.terms)
        found = set(vulnerabilities) | {c["term"] for c in candidates}
        covered = {self._term_domain[t] for t in found if t in self._term_domain}
        return set(DOMAINS) - covered


class AdaptiveSystem:
    """Feature 4: information-gain question order with a stopping rule.

    ``assess(answer)`` asks questions (``answer(control_id) -> label``) until every
    domain's score is certain enough, then estimates the unanswered controls.
    """

    name = "adaptive"
    description = "Feature 4: latent-class model, most informative question next, stop when every domain is certain"
    max_std: float | None = None

    def _model(self):
        from app.services import adaptive

        return adaptive.model()

    def _max_std(self) -> float:
        from app.config import get_settings

        return get_settings().adaptive_max_std if self.max_std is None else self.max_std

    def _finish(self, answers: dict[str, str]) -> dict:
        from app.services import adaptive

        p = adaptive.plan(answers, max_std=1.0, m=self._model())  # estimates only
        labels = {**{cid: e["label"] for cid, e in p.control_estimates.items()}, **answers}
        return {"asked": len(answers), "labels": labels}

    def assess(self, answer) -> dict:
        from app.services import adaptive

        answers: dict[str, str] = {}
        while True:
            p = adaptive.plan(answers, max_std=self._max_std(), m=self._model())
            if p.done:
                break
            answers[p.next_control] = answer(p.next_control)
        return self._finish(answers)


class FixedOrderMatchedSystem(AdaptiveSystem):
    """Same number of questions as the adaptive system for each organisation, but in
    questionnaire order; the same model estimates the rest. Isolates question choice."""

    name = "fixed-order-matched"
    description = "Questionnaire order, same number of questions as adaptive, same model for the rest"

    def assess(self, answer) -> dict:
        budget = AdaptiveSystem.assess(self, answer)["asked"]
        order = self._model().control_ids
        return self._finish({cid: answer(cid) for cid in order[:budget]})


class FullQuestionnaireSystem(AdaptiveSystem):
    name = "full-questionnaire"
    description = "Every control asked (the reference the others are compared with)"

    def assess(self, answer) -> dict:
        return self._finish({cid: answer(cid) for cid in self._model().control_ids})


SYSTEMS = {
    cls.name: cls
    for cls in (
        CurrentSystem,
        FlagEverythingSystem,
        BM25System,
        DenseSystem,
        HybridSystem,
        HybridRerankSystem,
        RulesGraderSystem,
        LLMGraderSystem,
        CascadeGraderSystem,
        PrefillBM25Rules,
        PrefillHybridRules,
        PrefillHybridCascade,
        KeywordCoverageSystem,
        SemanticCoverageSystem,
        SemanticGradedCoverageSystem,
        HybridCoverageSystem,
        SecureBERTMaskSystem,
        AdaptiveSystem,
        FixedOrderMatchedSystem,
        FullQuestionnaireSystem,
    )
}
