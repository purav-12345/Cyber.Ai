"""Hybrid index: BM25 + dense vectors, fused with Reciprocal Rank Fusion, then reranked."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

from app import telemetry
from app.services.retrieval import models
from app.services.retrieval.bm25 import BM25
from app.services.retrieval.chunking import Chunk

logger = logging.getLogger(__name__)
RRF_K = 60
# BM25's vote in the fusion. Tuned on the 60-document CI split (eval/README.md):
# dense alone ranked slightly better there, but keyword matching is kept at half
# weight so exact identifiers ("SOC 2", "CIS 5.4", product names) still surface.
BM25_WEIGHT = 0.5
MODES = ("bm25", "dense", "hybrid", "hybrid_rerank")


@dataclass
class SearchHit:
    chunk: Chunk
    score: float
    scores: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "score": round(self.score, 4),
            "scores": {k: round(v, 4) for k, v in self.scores.items()},
            "text": self.chunk.text,
            "citation": self.chunk.citation(),
        }


def _ranks(scores: list[float] | np.ndarray) -> dict[int, int]:
    order = np.argsort(-np.asarray(scores), kind="stable")
    return {int(i): r for r, i in enumerate(order, start=1)}


class HybridIndex:
    """In-memory index over chunks. ``embeddings`` may be supplied (e.g. loaded from the database)."""

    def __init__(
        self,
        chunks: list[Chunk],
        embeddings: np.ndarray | None = None,
        dense: bool = True,
        dense_search: Callable[[np.ndarray], list[tuple[int, float]]] | None = None,
    ) -> None:
        """``dense_search(query_vector) -> [(chunk position, score)]`` replaces in-memory vectors (pgvector)."""
        self.chunks = chunks
        self.bm25 = BM25([c.text for c in chunks])
        self.embeddings = embeddings
        self.dense_search = dense_search
        if dense and self.embeddings is None and dense_search is None and chunks:
            try:
                self.embeddings = models.embed_passages([c.text for c in chunks])
            except models.ModelUnavailable:
                logger.warning("Dense retrieval unavailable; falling back to BM25 only")
                self.embeddings = None

    @property
    def has_dense(self) -> bool:
        if self.dense_search is not None:
            return True
        return self.embeddings is not None and len(self.embeddings) == len(self.chunks)

    @telemetry.traced(
        "retrieval.search",
        lambda self, query, k=5, mode="hybrid_rerank", **kw: {"mode": mode, "chunks": len(self.chunks)},
    )
    def search(self, query: str, k: int = 5, mode: str = "hybrid_rerank", candidates: int = 20) -> list[SearchHit]:
        if not self.chunks:
            return []
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        if mode != "bm25" and not self.has_dense:
            mode = "bm25"

        with telemetry.stage("retrieval.bm25"):
            bm25_scores = self.bm25.scores(query)
        per_chunk: dict[int, dict[str, float]] = {i: {"bm25": s} for i, s in enumerate(bm25_scores)}

        if mode == "bm25":
            # Keyword search only returns chunks that share at least one term with the query.
            ranking = sorted((i for i in range(len(self.chunks)) if bm25_scores[i] > 0), key=lambda i: -bm25_scores[i])
            final = {i: bm25_scores[i] for i in ranking}
        else:
            with telemetry.stage("retrieval.dense"):
                q = models.embed_query(query)
                if self.dense_search is not None:
                    # Only the nearest chunks come back; the rest tie below them (no dense score).
                    dense_scores = np.full(len(self.chunks), -np.inf)
                    for i, s in self.dense_search(q):
                        dense_scores[i] = s
                else:
                    dense_scores = self.embeddings @ q
            for i, s in enumerate(dense_scores):
                if np.isfinite(s):
                    per_chunk[i]["dense"] = float(s)
            if mode == "dense":
                final = {i: float(s) for i, s in enumerate(dense_scores) if np.isfinite(s)}
            else:
                bm25_rank, dense_rank = _ranks(bm25_scores), _ranks(dense_scores)
                # A chunk with no keyword overlap gets no BM25 vote.
                final = {}
                for i in range(len(self.chunks)):
                    keyword = BM25_WEIGHT / (RRF_K + bm25_rank[i]) if bm25_scores[i] > 0 else 0.0
                    final[i] = keyword + 1 / (RRF_K + dense_rank[i])
                for i, s in final.items():
                    per_chunk[i]["rrf"] = s
            ranking = sorted(final, key=lambda i: -final[i])

        if mode == "hybrid_rerank":
            pool = ranking[:candidates]
            try:
                rr = models.rerank(query, [self.chunks[i].text for i in pool])
                for i, s in zip(pool, rr, strict=True):
                    per_chunk[i]["rerank"] = s
                final = dict(zip(pool, rr, strict=True))
                ranking = sorted(pool, key=lambda i: -final[i])
            except models.ModelUnavailable:
                logger.warning("Reranker unavailable; using fused ranking")

        return [SearchHit(self.chunks[i], float(final[i]), per_chunk[i]) for i in ranking[:k]]
