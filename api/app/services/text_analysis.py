"""Text extraction and term-ranking helpers (no ML dependencies)."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from typing import Any, BinaryIO

from pypdf import PdfReader

# Predefined security terms for masking (sample terms).
SECURITY_TERMS_CORPUS: list[str] = ["firewall", "malware", "intrusion", "encryption", "phishing", "DDoS"]

STOP_WORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "been",
    "but",
    "by",
    "can",
    "did",
    "do",
    "does",
    "for",
    "from",
    "had",
    "has",
    "have",
    "he",
    "her",
    "him",
    "his",
    "i",
    "if",
    "in",
    "into",
    "is",
    "it",
    "its",
    "me",
    "my",
    "of",
    "on",
    "or",
    "our",
    "ours",
    "please",
    "she",
    "so",
    "that",
    "the",
    "their",
    "theirs",
    "them",
    "there",
    "these",
    "they",
    "this",
    "those",
    "to",
    "us",
    "was",
    "we",
    "were",
    "what",
    "when",
    "where",
    "which",
    "who",
    "why",
    "will",
    "with",
    "would",
    "you",
    "your",
    "yours",
}

_WORD_RE = re.compile(r"[A-Za-z][A-Za-z\-]{2,}")


def extract_text_from_pdf(source: str | BinaryIO) -> str:
    """Extract the text of every page of a PDF (path or file-like object)."""
    reader = PdfReader(source)
    return "".join((page.extract_text() or "") for page in reader.pages)


def create_text_chunks(text: str, chunk_size: int = 512) -> list[str]:
    """Split text into fixed-size character chunks."""
    return [text[i : i + chunk_size] for i in range(0, len(text), chunk_size)]


def create_mask(chunks: Iterable[str], terms: Iterable[str]) -> list[str]:
    """Replace single-word security terms in each chunk with ``<mask>``."""
    lowered = {t.lower() for t in terms}
    masked = []
    for chunk in chunks:
        words = chunk.split()
        masked.append(" ".join("<mask>" if w.lower() in lowered else w for w in words))
    return masked


def normalize_candidate_term(term: str) -> str:
    """Normalize model/fallback candidate terms for ranking."""
    lowered = str(term).strip().lower().replace(" ", "")
    return re.sub(r"[^a-z0-9\-]", "", lowered)


def is_filtered_candidate(term: str) -> bool:
    """Return True for unusable candidate terms like stop words/noise."""
    if not term or term.isdigit() or len(term) < 3:
        return True
    return term in STOP_WORDS


def aggregate_prediction_candidates(predictions: list[list[Any]], top_n: int = 10) -> list[dict]:
    """Aggregate and rank model candidates across all masked positions."""
    term_scores: dict[str, float] = {}
    for sublist in predictions:
        for item in sublist:
            if isinstance(item, dict):
                term = str(item.get("term", "")).strip().lower()
                score = float(item.get("score", 0.0))
            else:
                term = str(item).strip().lower()
                score = 0.0
            term = normalize_candidate_term(term)
            if is_filtered_candidate(term):
                continue
            # Keep the strongest observed confidence for each candidate term.
            term_scores[term] = max(term_scores.get(term, 0.0), score)

    if not term_scores:
        return []
    ranked = sorted(term_scores.items(), key=lambda x: x[1], reverse=True)[:top_n]
    max_score = ranked[0][1] if ranked[0][1] > 0 else 1.0
    return [{"term": term, "score": round(score / max_score, 4)} for term, score in ranked]


def extract_fallback_candidates(doc_text: str, terms: list[str], top_n: int = 10) -> list[dict]:
    """Build ranked candidates from text statistics when model output is unavailable."""
    words = _WORD_RE.findall(doc_text.lower())
    if not words:
        return [{"term": term.lower(), "score": 0.0} for term in terms[:top_n]]

    counts = Counter(words)
    max_count = max(counts.values())
    security_terms = {term.lower() for term in terms}

    ranked_terms: list[tuple[str, int]] = []
    # Prioritize known security terms found in the document.
    for term in sorted(security_terms):
        if term in counts:
            ranked_terms.append((term, counts[term]))
    # Fill with the most frequent remaining terms for richer context.
    for term, count in counts.most_common():
        if term in security_terms or term in STOP_WORDS:
            continue
        ranked_terms.append((term, count))

    deduped: list[dict] = []
    seen: set[str] = set()
    for term, count in ranked_terms:
        if term in seen:
            continue
        seen.add(term)
        deduped.append({"term": term, "score": round(count / max_count, 4)})
        if len(deduped) >= top_n:
            break
    return deduped or [{"term": term.lower(), "score": 0.0} for term in terms[:top_n]]


def extract_corpus_hits(doc_text: str, terms: list[str], top_n: int = 10) -> list[str]:
    """Return ranked corpus terms that are actually present in the document."""
    counts = Counter(_WORD_RE.findall(doc_text.lower()))
    if not counts:
        return []
    hits = [(t.lower(), counts[t.lower()]) for t in terms if t.lower() in counts]
    hits.sort(key=lambda x: (-x[1], x[0]))
    return [term for term, _ in hits[:top_n]]


def generate_vulnerabilities(predictions: list[list[Any]], terms: list[str]) -> tuple[list[str], list[dict]]:
    """Generate vulnerabilities (predicted terms outside the corpus) and ranked candidates."""
    top_candidates = aggregate_prediction_candidates(predictions, top_n=10)
    known = {term.lower() for term in terms}
    vulnerabilities = [item["term"] for item in top_candidates if item["term"] not in known]
    return vulnerabilities, top_candidates
