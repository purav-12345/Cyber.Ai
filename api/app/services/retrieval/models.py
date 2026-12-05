"""Local embedding and reranking models (ONNX via fastembed, CPU-friendly).

Models are downloaded once into ``MODEL_CACHE_DIR`` and run locally: no document
text leaves the server.
"""

from __future__ import annotations

import logging
from functools import lru_cache

import numpy as np

from app.config import get_settings

logger = logging.getLogger(__name__)


class ModelUnavailable(RuntimeError):
    pass


@lru_cache(maxsize=1)
def embedder():
    settings = get_settings()
    try:
        from fastembed import TextEmbedding

        return TextEmbedding(settings.embedding_model, cache_dir=str(settings.model_cache_dir))
    except Exception as exc:  # pragma: no cover - optional dependency / download
        raise ModelUnavailable(f"Embedding model unavailable: {exc}") from exc


@lru_cache(maxsize=1)
def reranker():
    settings = get_settings()
    try:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        return TextCrossEncoder(settings.reranker_model, cache_dir=str(settings.model_cache_dir))
    except Exception as exc:  # pragma: no cover
        raise ModelUnavailable(f"Reranker model unavailable: {exc}") from exc


def _normalise(matrix: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    return matrix / np.clip(norms, 1e-12, None)


def embed_passages(texts: list[str]) -> np.ndarray:
    if not texts:
        return np.zeros((0, 0), dtype=np.float32)
    return _normalise(np.asarray(list(embedder().passage_embed(texts, batch_size=EMBED_BATCH)), dtype=np.float32))


def embed_query(text: str) -> np.ndarray:
    return _normalise(np.asarray(list(embedder().query_embed([text])), dtype=np.float32))[0]


# Small batches bound memory when many long passages are embedded or reranked.
EMBED_BATCH = 32
RERANK_BATCH = 16


def rerank(query: str, texts: list[str]) -> list[float]:
    return [float(s) for s in reranker().rerank(query, texts, batch_size=RERANK_BATCH)]


def reset() -> None:
    embedder.cache_clear()
    reranker.cache_clear()
