"""Caches of model outputs and the Redis parse queue (feature 23)."""

from __future__ import annotations

import numpy as np
import pytest

from app.config import get_settings
from app.services import jobs
from app.services.retrieval import models


class _FakeEmbedder:
    def __init__(self):
        self.seen: list[str] = []

    def _vec(self, t: str) -> np.ndarray:
        rng = np.random.default_rng(abs(hash(t)) % 2**32)
        return rng.normal(size=8).astype(np.float32)

    def passage_embed(self, texts, batch_size=None):
        self.seen += list(texts)
        return [self._vec(t) for t in texts]

    def query_embed(self, texts):
        self.seen += [f"q:{t}" for t in texts]
        return [self._vec("q" + t) for t in texts]


class _FakeReranker:
    def __init__(self):
        self.pairs = 0

    def rerank(self, query, texts, batch_size=None):
        self.pairs += len(texts)
        return [float(len(t)) for t in texts]


@pytest.fixture
def fakes(monkeypatch):
    e, r = _FakeEmbedder(), _FakeReranker()
    for name, obj in (("embedder", e), ("reranker", r)):
        f = lambda obj=obj: obj  # noqa: E731
        f.cache_clear = lambda: None  # the suite's cache reset may run before monkeypatch is undone
        monkeypatch.setattr(models, name, f)
    return e, r


def test_embeddings_are_cached_and_identical(fakes):
    e, _ = fakes
    first = models.embed_passages(["a", "b", "a"])
    assert e.seen == ["a", "b"]  # a duplicate in one batch is embedded once
    second = models.embed_passages(["b", "c", "a"])
    assert e.seen == ["a", "b", "c"]
    np.testing.assert_array_equal(second[0], first[1])
    np.testing.assert_array_equal(second[2], first[0])
    q = models.embed_query("mfa?")
    q[:] = 0  # callers cannot corrupt the cache
    assert np.linalg.norm(models.embed_query("mfa?")) == pytest.approx(1.0)
    assert e.seen.count("q:mfa?") == 1
    stats = models.cache_stats()
    assert stats["passage"]["hits"] == 2 and stats["passage"]["misses"] == 4 and stats["query"]["hits"] == 1


def test_rerank_scores_are_cached_per_query(fakes):
    _, r = fakes
    assert models.rerank("q", ["aa", "b"]) == [2.0, 1.0]
    assert models.rerank("q", ["b", "ccc"]) == [1.0, 3.0]
    assert r.pairs == 3
    models.rerank("other", ["b"])
    assert r.pairs == 4


def test_cache_size_limits_and_switch_off(fakes, monkeypatch):
    e, _ = fakes
    monkeypatch.setenv("EMBED_CACHE_SIZE", "2")
    get_settings.cache_clear()
    models._caches.cache_clear()
    models.embed_passages(["a", "b", "c"])  # "a" is evicted
    models.embed_passages(["a", "c"])
    assert e.seen == ["a", "b", "c", "a"]
    monkeypatch.setenv("EMBED_CACHE_SIZE", "0")
    get_settings.cache_clear()
    models._caches.cache_clear()
    models.embed_passages(["a"])
    models.embed_passages(["a"])
    assert e.seen[-2:] == ["a", "a"]


def test_performance_endpoint(client):
    body = client.get("/health/performance").json()
    assert set(body["caches"]) == {"passage", "query", "rerank", "grade"}
    assert body["job_queue"]["backend"] == "thread" and body["process"]["cpu_seconds"] > 0


@pytest.fixture
def fake_queue(monkeypatch):
    fakeredis = pytest.importorskip("fakeredis")
    rq = pytest.importorskip("rq")
    conn = fakeredis.FakeStrictRedis()
    monkeypatch.setenv("JOB_QUEUE", "rq")
    get_settings.cache_clear()
    monkeypatch.setattr(jobs, "_queue", lambda: rq.Queue(jobs.QUEUE_NAME, connection=conn))
    return conn, rq


def test_redis_queue_carries_no_content_and_a_worker_parses(client, fake_queue):
    conn, rq = fake_queue
    secret_text = b"Backups run nightly and restores are tested every quarter."
    r = client.post("/upload?background=true", files={"file": ("b.txt", secret_text, "text/plain")})
    assert r.status_code == 202
    job = r.json()["job"]
    assert job["status"] == "queued"
    for key in conn.keys("*"):  # nothing in Redis holds the document's words
        dump = conn.dump(key) or b""
        assert b"restores are tested" not in dump
    q = jobs._queue()
    queued = q.fetch_job(job["id"])
    assert queued.args[5].startswith("tenants/") and not queued.args[5].startswith("/")
    assert client.get("/health/performance").json()["job_queue"]["queued"] == 1
    rq.SimpleWorker([q], connection=conn).work(burst=True)
    done = client.get(f"/jobs/{job['id']}").json()
    assert done["status"] == "done" and done["document_id"]
    hits = client.post("/search", json={"query": "restores tested"}).json()["results"]
    assert hits and "restores" in hits[0]["text"]


def test_worker_refuses_paths_outside_the_data_dir(client):
    from app.db import session_scope
    from app.models import ParseJob

    with session_scope() as session:
        session.add(ParseJob(id="evil", tenant_id="org_test", filename="a.txt", status="queued", extension=".txt"))
    jobs.run_queued("evil", "org_test", "u", "a.txt", ".txt", "../../etc/passwd")
    assert client.get("/jobs/evil").json()["status"] == "failed"


def test_llm_grades_are_cached_but_errors_are_not(monkeypatch):
    from app.services import grading
    from app.services.grading import local_llm
    from app.services.retrieval import models

    calls = []

    def fake(question, answer, context=None):
        calls.append(answer)
        if answer.startswith("bad"):
            raise local_llm.InvalidOutput("nope")
        return grading.Grade("partial", 2, 0.8, method="local_llm", cues=["c"])

    models.reset()
    monkeypatch.setattr(local_llm, "grade", fake)
    a = grading.grade("Do you review access?", "We look at it sometimes.", strategy="llm")
    a.cues.append("changed by the caller")
    b = grading.grade("Do you review access?", "We look at it sometimes.", strategy="llm")
    assert b.label == "partial" and "changed by the caller" not in b.cues and len(calls) == 1
    grading.grade("Do you review access?", "bad output", strategy="llm")
    grading.grade("Do you review access?", "bad output", strategy="llm")
    assert len(calls) == 3 and models.cache_stats()["grade"]["hits"] == 1
    models.reset()
