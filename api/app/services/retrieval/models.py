"""Local embedding and reranking models (ONNX via fastembed, CPU-friendly).

Models are downloaded once into ``MODEL_CACHE_DIR`` and run locally: no document
text leaves the server.

Results are cached in memory (feature 23): passage and query vectors keyed by a
hash of the text, and reranker scores keyed by the hashes of the query and the
passage. The same sentences are embedded again and again (coverage analysis,
contradiction checks, re-indexing, repeated questions), so a cache hit skips
the model entirely. Sizes are capped (``EMBED_CACHE_SIZE``, ``RERANK_CACHE_SIZE``;
0 turns a cache off) and least recently used entries are dropped first.

With ``CACHE_BACKEND=redis`` (feature 33) each in-process cache sits in front of
a cache in Redis that every API process and worker shares: a vector or score one
instance computed is a network round trip away for the others, instead of a model
call. Entries are namespaced by the model that produced them, so changing a model
never serves the old model's results, and expire after ``SHARED_CACHE_TTL``
seconds. Values are stored as raw float32 bytes or JSON (never pickled). If Redis
fails, the cache behaves as a miss and the model is called: a cache outage slows
requests down but never fails them.
"""

from __future__ import annotations

import hashlib
import json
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

        return TextEmbedding(
            settings.embedding_model, cache_dir=str(settings.model_cache_dir), threads=settings.model_threads
        )
    except Exception as exc:  # pragma: no cover - optional dependency / download
        raise ModelUnavailable(f"Embedding model unavailable: {exc}") from exc


@lru_cache(maxsize=1)
def reranker():
    settings = get_settings()
    try:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        return TextCrossEncoder(
            settings.reranker_model, cache_dir=str(settings.model_cache_dir), threads=settings.model_threads
        )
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

    def get_many(self, keys: list) -> list:
        return [self.get(k) for k in keys]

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


class _Codec:
    """How a cached value is stored in Redis: float32 bytes for vectors and scores, JSON for grades."""

    def __init__(self, kind: str) -> None:
        self.kind = kind

    def dump(self, value) -> bytes:
        if self.kind == "vector":
            return np.asarray(value, dtype=np.float32).tobytes()
        if self.kind == "score":
            return np.float32(value).tobytes()
        return json.dumps(value).encode()

    def load(self, raw: bytes):
        if self.kind == "vector":
            return np.frombuffer(raw, dtype=np.float32).copy()
        if self.kind == "score":
            return float(np.frombuffer(raw, dtype=np.float32)[0])
        return json.loads(raw)


class _Shared:
    """An in-process LRU in front of a cache in Redis shared by every process (feature 33)."""

    def __init__(self, local: _LRU, client, namespace: str, codec: _Codec, ttl: int) -> None:
        self.local, self.client, self.namespace, self.codec, self.ttl = local, client, namespace, codec, ttl
        self.size = local.size
        self.shared_hits = self.shared_misses = self.errors = 0
        self.lock = threading.Lock()

    def _redis_key(self, key) -> str:
        parts = key if isinstance(key, tuple) else (key,)
        return f"{self.namespace}:" + ".".join(p.hex() for p in parts)

    def _count(self, hits: int, misses: int, errors: int = 0) -> None:
        with self.lock:
            self.shared_hits += hits
            self.shared_misses += misses
            self.errors += errors

    def get_many(self, keys: list) -> list:
        found = self.local.get_many(keys)
        missing = [i for i, v in enumerate(found) if v is None]
        if not missing or self.size <= 0:
            return found
        try:
            raw = self.client.mget([self._redis_key(keys[i]) for i in missing])
        except Exception as exc:  # a cache outage must never fail a request
            logger.warning("Shared cache unavailable (%s); computing instead", exc)
            self._count(0, len(missing), 1)
            return found
        hits = 0
        for i, r in zip(missing, raw, strict=True):
            if r is not None:
                found[i] = self.codec.load(r)
                self.local.put(keys[i], found[i])
                hits += 1
        self._count(hits, len(missing) - hits)
        return found

    def get(self, key):
        return self.get_many([key])[0]

    def put_many(self, items: list[tuple]) -> None:
        if self.size <= 0 or not items:
            return
        for k, v in items:
            self.local.put(k, v)
        try:
            pipe = self.client.pipeline(transaction=False)
            for k, v in items:
                pipe.set(self._redis_key(k), self.codec.dump(v), ex=self.ttl)
            pipe.execute()
        except Exception as exc:
            logger.warning("Could not write to the shared cache (%s)", exc)
            self._count(0, 0, 1)

    def put(self, key, value) -> None:
        self.put_many([(key, value)])

    def stats(self) -> dict:
        out = self.local.stats()
        total = self.shared_hits + self.shared_misses
        out["shared"] = {
            "hits": self.shared_hits,
            "misses": self.shared_misses,
            "errors": self.errors,
            "hit_rate": round(self.shared_hits / total, 3) if total else None,
        }
        return out


def _put_many(cache, items: list[tuple]) -> None:
    if isinstance(cache, _Shared):
        cache.put_many(items)
    else:
        for k, v in items:
            cache.put(k, v)


def _model_id(name: str) -> str:
    return hashlib.blake2b(name.encode(), digest_size=6).hexdigest()


@lru_cache(maxsize=1)
def _caches() -> dict:
    settings = get_settings()
    local = {
        "passage": _LRU(settings.embed_cache_size),
        "query": _LRU(min(settings.embed_cache_size, 10_000)),
        "rerank": _LRU(settings.rerank_cache_size),
        "grade": _LRU(settings.grade_cache_size),  # used by app.services.grading
    }
    if settings.cache_backend != "redis":
        return local
    if not settings.redis_url:
        raise RuntimeError("CACHE_BACKEND=redis needs REDIS_URL")
    import redis

    client = redis.Redis.from_url(settings.redis_url, socket_timeout=2, socket_connect_timeout=2)
    # Namespaces carry the model that produced the value: a new model never reads an old model's results.
    spaces = {
        "passage": (f"emb:{_model_id(settings.embedding_model)}:p", _Codec("vector")),
        "query": (f"emb:{_model_id(settings.embedding_model)}:q", _Codec("vector")),
        "rerank": (f"rr:{_model_id(settings.reranker_model)}", _Codec("score")),
        "grade": ("grade", _Codec("json")),  # the grade key already covers the grader model and prompt
    }
    return {
        name: _Shared(local[name], client, f"cyberai:cache:{ns}", codec, settings.shared_cache_ttl)
        for name, (ns, codec) in spaces.items()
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
    found = cache.get_many(keys)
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
        _put_many(cache, list(fresh.items()))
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
    found = cache.get_many(keys)
    todo = [i for i, v in enumerate(found) if v is None]
    if todo:
        scores = reranker().rerank(query, [texts[i] for i in todo], batch_size=RERANK_BATCH)
        for i, s in zip(todo, scores, strict=True):
            found[i] = float(s)
        _put_many(cache, [(keys[i], found[i]) for i in todo])
    return found


def reset() -> None:
    embedder.cache_clear()
    reranker.cache_clear()
    _caches.cache_clear()
