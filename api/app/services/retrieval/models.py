"""Local embedding and reranking models (ONNX via fastembed, CPU-friendly).

Models are downloaded once into ``MODEL_CACHE_DIR`` and run locally: no document
text leaves the server.

Results are cached in memory (feature 23): passage and query vectors keyed by a
hash of the text, and reranker scores keyed by the hashes of the query and the
passage. The same sentences are embedded again and again (coverage analysis,
contradiction checks, re-indexing, repeated questions), so a cache hit skips
the model entirely. Sizes are capped (``EMBED_CACHE_SIZE``, ``RERANK_CACHE_SIZE``;
0 turns a cache off) and least recently used entries are dropped first.
"""

from __future__ import annotations

import hashlib
import logging
import threading
from collections import OrderedDict
from functools import lru_cache

import numpy as np

from app import telemetry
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


class _LRU:
    """A thread-safe LRU map with hit and miss counters."""

    def __init__(self, size: int) -> None:
        self.size = size
        self.data: OrderedDict = OrderedDict()
        self.lock = threading.Lock()
        self.hits = self.misses = 0

    def get(self, key):
        with self.lock:
            value = self.data.get(key)
            if value is None:
                self.misses += 1
                return None
            self.data.move_to_end(key)
            self.hits += 1
            return value

    def put(self, key, value) -> None:
        if self.size <= 0:
            return
        with self.lock:
            self.data[key] = value
            self.data.move_to_end(key)
            while len(self.data) > self.size:
                self.data.popitem(last=False)

    def stats(self) -> dict:
        total = self.hits + self.misses
        return {
            "entries": len(self.data),
            "capacity": self.size,
            "hits": self.hits,
            "misses": self.misses,
            "hit_rate": round(self.hits / total, 3) if total else None,
        }


@lru_cache(maxsize=1)
def _caches() -> dict[str, _LRU]:
    settings = get_settings()
    return {
        "passage": _LRU(settings.embed_cache_size),
        "query": _LRU(min(settings.embed_cache_size, 10_000)),
        "rerank": _LRU(settings.rerank_cache_size),
        "grade": _LRU(settings.grade_cache_size),  # used by app.services.grading
    }


def _key(text: str) -> bytes:
    return hashlib.blake2b(text.encode("utf-8", "surrogatepass"), digest_size=16).digest()


def cache_stats() -> dict:
    return {name: c.stats() for name, c in _caches().items()}


def _normalise(matrix: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    return matrix / np.clip(norms, 1e-12, None)


# Small batches bound memory when many long passages are embedded or reranked.
EMBED_BATCH = 32
RERANK_BATCH = 16


@telemetry.traced("embed.passages", lambda texts: {"texts": len(texts)})
def embed_passages(texts: list[str]) -> np.ndarray:
    if not texts:
        return np.zeros((0, 0), dtype=np.float32)
    cache = _caches()["passage"]
    keys = [_key(t) for t in texts]
    found = [cache.get(k) for k in keys]
    todo: dict[bytes, int] = {}  # first position of each text still to embed (duplicates embedded once)
    for i, (k, v) in enumerate(zip(keys, found, strict=True)):
        if v is None and k not in todo:
            todo[k] = i
    if todo:
        new = _normalise(
            np.asarray(
                list(embedder().passage_embed([texts[i] for i in todo.values()], batch_size=EMBED_BATCH)),
                dtype=np.float32,
            )
        )
        fresh = dict(zip(todo, new, strict=True))
        for k, v in fresh.items():
            cache.put(k, v)
        found = [v if v is not None else fresh[k] for k, v in zip(keys, found, strict=True)]
    return np.stack(found)


@telemetry.traced("embed.query")
def embed_query(text: str) -> np.ndarray:
    cache, k = _caches()["query"], _key(text)
    v = cache.get(k)
    if v is None:
        v = _normalise(np.asarray(list(embedder().query_embed([text])), dtype=np.float32))[0]
        cache.put(k, v)
    return v.copy()


@telemetry.traced("rerank", lambda query, texts: {"texts": len(texts)})
def rerank(query: str, texts: list[str]) -> list[float]:
    cache, q = _caches()["rerank"], _key(query)
    keys = [(q, _key(t)) for t in texts]
    found = [cache.get(k) for k in keys]
    todo = [i for i, v in enumerate(found) if v is None]
    if todo:
        scores = reranker().rerank(query, [texts[i] for i in todo], batch_size=RERANK_BATCH)
        for i, s in zip(todo, scores, strict=True):
            found[i] = float(s)
            cache.put(keys[i], found[i])
    return found


def reset() -> None:
    embedder.cache_clear()
    reranker.cache_clear()
    _caches.cache_clear()
