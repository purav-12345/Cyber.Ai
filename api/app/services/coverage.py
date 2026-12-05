"""Domain coverage and gap detection for policy documents.

Three methods, benchmarked against each other in ``eval/`` (feature 6):

``keyword``
    Counts occurrences of each domain's vocabulary (knowledge_base.json keywords
    and best practices, plus the ~240-term kb.py corpus assigned to domains in
    ``data/domain_vocabulary.json``). A domain with too few mentions is a gap.
    Needs no model; used when embeddings are unavailable.

``semantic``
    Splits the document into sentences, embeds them with the local search
    model and assigns each sentence to the domain whose vocabulary it is
    closest to (if it is close enough to any). A domain with too few sentences
    about it is a gap. Catches paraphrases a keyword list misses.

``semantic_graded``
    As ``semantic``, but each sentence counts with the credit of its grade
    (feature 5 rules grader: yes = 1, partial = 0.5, no / unknown = 0), so
    "MFA is not enforced" is evidence of a gap, not of coverage.

``hybrid``
    Keyword count plus graded semantic evidence: the two signals fail on
    different documents (wording outside the vocabulary vs. negated mentions).

Sentences are embedded with their section heading ("Access Control: Reviews
are quarterly."), because a policy's structure says what a sentence is about.

The score is the amount of evidence for a domain; ``gap_below`` is tuned on the
CI split of the synthetic corpus and checked on held-out and real documents.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np

from app import telemetry
from app.services import grading
from app.services.retrieval import chunk_text, models

DATA = Path(__file__).resolve().parents[1] / "data" / "domain_vocabulary.json"
METHODS = ("keyword", "semantic", "semantic_graded", "hybrid")
CREDIT = {"yes": 1.0, "partial": 0.5, "no": 0.0, "unknown": 0.0}
_SENTENCE = re.compile(r"(?<=[.!?;])\s+|\n+")
MIN_WORDS = 4

# Tuned on the CI split (eval/cyberai_eval, docs 0-59); see eval/reports/gap-detection.md.
PARAMS = {
    "keyword": {"gap_below": 5.5},
    "semantic": {"min_similarity": 0.60, "gap_below": 4.5},
    "semantic_graded": {"min_similarity": 0.68, "gap_below": 4.0},
    "hybrid": {"min_similarity": 0.68, "keyword_weight": 1.0, "gap_below": 9.5},
}


@lru_cache(maxsize=1)
def vocabulary() -> dict[str, dict]:
    return json.loads(DATA.read_text())["domains"]


def domains() -> list[str]:
    return list(vocabulary())


def reference_phrases(domain: str) -> list[str]:
    v = vocabulary()[domain]
    return [domain.replace("_", " ")] + v["keywords"] + v["best_practices"] + v["terms"]


@lru_cache(maxsize=1)
def _reference_vectors() -> dict[str, np.ndarray]:
    return {d: models.embed_passages(reference_phrases(d)) for d in domains()}


@lru_cache(maxsize=1)
def _keyword_patterns() -> dict[str, re.Pattern]:
    out = {}
    for d in domains():
        phrases = sorted({p.lower() for p in reference_phrases(d)}, key=len, reverse=True)
        alternatives = "|".join(re.escape(p).replace(r"\ ", r"[\s-]+") for p in phrases)
        out[d] = re.compile(rf"\b(?:{alternatives})s?\b", re.IGNORECASE)
    return out


def sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE.split(text) if len(s.split()) >= MIN_WORDS]


def document_sentences(text: str) -> list[tuple[str, str]]:
    """(sentence, its innermost section heading) in document order."""
    out = []
    for chunk in chunk_text(text, "coverage"):
        heading = chunk.section.split(" > ")[-1] if chunk.section else ""
        out.extend((s, heading) for s in sentences(chunk.text))
    return out


@dataclass
class DomainCoverage:
    domain: str
    score: float
    is_gap: bool
    sentences: int = 0
    evidence: list[dict] = field(default_factory=list)  # strongest supporting / contradicting sentences

    def to_dict(self) -> dict:
        return {
            "domain": self.domain,
            "score": round(self.score, 3),
            "is_gap": self.is_gap,
            "sentences": self.sentences,
            "evidence": self.evidence,
        }


def keyword_scores(text: str) -> dict[str, float]:
    return {d: float(len(p.findall(text))) for d, p in _keyword_patterns().items()}


def assign_sentences(units: list[tuple[str, str]], min_similarity: float) -> tuple[np.ndarray, np.ndarray]:
    """Return (domain index or -1, similarity) for each (sentence, heading)."""
    if not units:
        return np.zeros(0, dtype=int), np.zeros(0)
    vecs = models.embed_passages([f"{h}: {s}" if h else s for s, h in units])
    refs = _reference_vectors()
    # similarity to a domain = mean of its three closest reference phrases
    sims = np.stack([np.sort(vecs @ refs[d].T, axis=1)[:, -3:].mean(axis=1) for d in domains()], axis=1)
    best = sims.max(axis=1)
    top = sims.argmax(axis=1)
    top[best < min_similarity] = -1
    return top, best


def analyse(text: str, method: str = "semantic_graded", params: dict | None = None) -> list[DomainCoverage]:
    """Coverage of every domain in one document's text."""
    return analyse_units(document_sentences(text) if method != "keyword" else [], text, method, params)


@telemetry.traced(
    "coverage", lambda chunks, method="semantic_graded", *a, **k: {"chunks": len(chunks), "method": method}
)
def analyse_chunks(chunks: list, method: str = "semantic_graded", params: dict | None = None) -> list[DomainCoverage]:
    """Coverage over already-chunked documents (an organisation's uploaded policies)."""
    units = [(s, c.section.split(" > ")[-1] if c.section else "") for c in chunks for s in sentences(c.text)]
    # keyword counts see each heading once, as they would in the original text
    headings = dict.fromkeys(h for c in chunks if c.section for h in c.section.split(" > "))
    text = "\n".join([*headings, *(c.text for c in chunks)])
    return analyse_units(units, text, method, params)


def analyse_units(
    units: list[tuple[str, str]], text: str, method: str = "semantic_graded", params: dict | None = None
) -> list[DomainCoverage]:
    if method not in METHODS:
        raise ValueError(f"unknown coverage method {method!r}")
    p = {**PARAMS[method], **(params or {})}
    if method == "keyword":
        return [DomainCoverage(d, s, s < p["gap_below"]) for d, s in keyword_scores(text).items()]

    top, sim = assign_sentences(units, p["min_similarity"])
    graded = method in ("semantic_graded", "hybrid")
    keywords = keyword_scores(text) if method == "hybrid" else {}
    out = []
    for j, d in enumerate(domains()):
        idx = np.flatnonzero(top == j)
        labels = [grading.grade("", units[i][0], strategy="rules").label for i in idx] if graded else ["yes"] * len(idx)
        score = float(sum(CREDIT[label] for label in labels))
        if method == "hybrid":
            score = keywords[d] + p["keyword_weight"] * score
        ranked = sorted(zip(idx, labels, strict=True), key=lambda x: -sim[x[0]])[:3]
        evidence = [{"sentence": units[i][0], "similarity": round(float(sim[i]), 3), "label": lab} for i, lab in ranked]
        out.append(DomainCoverage(d, score, score < p["gap_below"], sentences=len(idx), evidence=evidence))
    return out


def gaps(text: str, method: str = "semantic_graded", params: dict | None = None) -> set[str]:
    return {c.domain for c in analyse(text, method, params) if c.is_gap}


def default_method() -> str:
    """Hybrid when the embedding model is enabled and loads, otherwise keyword counting."""
    from app.config import get_settings

    if not get_settings().enable_dense:
        return "keyword"
    try:
        models.embedder()
        return "hybrid"
    except models.ModelUnavailable:
        return "keyword"


def reset() -> None:
    _reference_vectors.cache_clear()


def strength(c: DomainCoverage, method: str) -> float:
    """0-1 for the heat map: evidence relative to the gap threshold (1 = twice the threshold)."""
    return round(min(1.0, c.score / (2 * PARAMS[method]["gap_below"])), 3)
