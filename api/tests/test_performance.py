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
    monkeypatch.setattr(jobs, "_redis", lambda: conn)
    return conn, rq


def test_redis_queue_carries_no_content_and_a_worker_parses(client, fake_queue, monkeypatch):
    conn, rq = fake_queue
    monkeypatch.setenv("JOB_PAYLOAD", "volume")  # the feature 23 layout: the worker shares DATA_DIR
    get_settings.cache_clear()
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


def _shared_backend(monkeypatch, conn):
    """Point the model caches at one (fake) Redis, as if this were a fresh API process (feature 33)."""
    import redis

    monkeypatch.setenv("CACHE_BACKEND", "redis")
    monkeypatch.setenv("REDIS_URL", "redis://cache:6379/0")
    monkeypatch.setattr(redis.Redis, "from_url", staticmethod(lambda *a, **k: conn))
    get_settings.cache_clear()
    models._caches.cache_clear()


def test_shared_cache_serves_another_process(fakes, monkeypatch):
    fakeredis = pytest.importorskip("fakeredis")
    from app.services import grading
    from app.services.grading import local_llm

    e, r = fakes
    conn = fakeredis.FakeStrictRedis()
    _shared_backend(monkeypatch, conn)
    graded = []
    monkeypatch.setattr(
        local_llm,
        "grade",
        lambda q, a, c=None: graded.append(a) or grading.Grade("yes", 3, 0.9, method="local_llm", model="m.gguf"),
    )
    first = models.embed_passages(["a", "b"])
    q1 = models.embed_query("mfa?")
    models.rerank("q", ["aa", "b"])
    grading.grade("Do you use MFA?", "Yes, everywhere.", strategy="llm")
    assert e.seen == ["a", "b", "q:mfa?"] and r.pairs == 2 and graded == ["Yes, everywhere."]

    _shared_backend(monkeypatch, conn)  # "another instance": empty in-process caches, same Redis
    second = models.embed_passages(["b", "a", "c"])
    np.testing.assert_array_equal(second[0], first[1])
    np.testing.assert_allclose(models.embed_query("mfa?"), q1)
    assert models.rerank("q", ["b", "aa"]) == [1.0, 2.0]
    g = grading.grade("Do you use MFA?", "Yes, everywhere.", strategy="llm")
    assert g.label == "yes" and g.model == "m.gguf"
    assert e.seen == ["a", "b", "q:mfa?", "c"] and r.pairs == 2 and len(graded) == 1  # only "c" was new
    shared = models.cache_stats()["passage"]["shared"]
    assert shared["hits"] == 2 and shared["misses"] == 1
    assert all(k.startswith(b"cyberai:cache:") and conn.ttl(k) > 0 for k in conn.keys())


def test_shared_cache_is_per_model_and_survives_an_outage(fakes, monkeypatch):
    fakeredis = pytest.importorskip("fakeredis")
    e, _ = fakes
    server = fakeredis.FakeServer()
    conn = fakeredis.FakeStrictRedis(server=server)
    _shared_backend(monkeypatch, conn)
    models.embed_passages(["a"])
    monkeypatch.setenv("EMBEDDING_MODEL", "another/model")
    _shared_backend(monkeypatch, conn)
    models.embed_passages(["a"])
    assert e.seen == ["a", "a"]  # another model's vectors are never served

    server.connected = False  # Redis goes away: requests still work, the model is called instead
    _shared_backend(monkeypatch, conn)
    assert models.embed_passages(["a", "z"]).shape[0] == 2
    assert models.cache_stats()["passage"]["shared"]["errors"] >= 1
    models._caches.cache_clear()


def test_worker_needs_no_shared_disk(client, fake_queue, monkeypatch, tmp_path):
    """Feature 34: the worker gets the encrypted upload from Redis, so it can run on another machine."""
    conn, rq = fake_queue
    secret_text = b"Backups run nightly and restores are tested every quarter."
    job = client.post("/upload?background=true", files={"file": ("b.txt", secret_text, "text/plain")}).json()["job"]
    key = f"{jobs.PAYLOAD_PREFIX}{job['id']}"
    assert conn.exists(key) and 0 < conn.ttl(key) <= 86400
    for k in conn.keys("*"):  # the payload is ciphertext: Redis never holds the words
        assert b"restores are tested" not in (conn.dump(k) or b"")
    queued = jobs._queue().fetch_job(job["id"])
    assert queued.func_name.endswith("run_payload") and not any("tenants/" in str(a) for a in queued.args)

    api_data_dir = str(get_settings().data_dir)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "worker-disk"))  # the worker's own, empty disk
    get_settings.cache_clear()
    rq.SimpleWorker([jobs._queue()], connection=conn).work(burst=True)
    monkeypatch.setenv("DATA_DIR", api_data_dir)  # back to the API's settings
    get_settings.cache_clear()
    done = client.get(f"/jobs/{job['id']}").json()
    assert done["status"] == "done" and not conn.exists(key)  # payload deleted once parsed
    assert not (tmp_path / "worker-disk").exists() or not any((tmp_path / "worker-disk").rglob("*.enc"))
    hits = client.post("/search", json={"query": "restores tested"}).json()["results"]
    assert hits and "restores" in hits[0]["text"]


def test_worker_refuses_foreign_keys_and_expired_payloads(client, fake_queue):
    conn, _ = fake_queue
    from app.db import session_scope
    from app.models import ParseJob

    conn.set("cyberai:cache:other", b"x")
    with session_scope() as session:
        for jid in ("j1", "j2"):
            session.add(ParseJob(id=jid, tenant_id="org_test", filename="a.txt", status="queued", extension=".txt"))
    jobs.run_payload("j1", "org_test", "u", "a.txt", ".txt", "cyberai:cache:other")
    jobs.run_payload("j2", "org_test", "u", "a.txt", ".txt", f"{jobs.PAYLOAD_PREFIX}gone")
    assert client.get("/jobs/j1").json()["status"] == "failed" and conn.exists("cyberai:cache:other")
    assert client.get("/jobs/j2").json()["status"] == "failed"


def test_worker_without_the_key_fails_clearly(client, fake_queue, monkeypatch, tmp_path):
    from app.services import crypto

    conn, rq = fake_queue
    job = client.post("/upload?background=true", files={"file": ("b.txt", b"Backups run.", "text/plain")}).json()["job"]
    api_data_dir = str(get_settings().data_dir)
    monkeypatch.delenv("DATA_ENCRYPTION_KEY")  # a worker deployed without the API's key, on its own disk
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "worker-disk"))
    get_settings.cache_clear()
    crypto.reset()
    rq.SimpleWorker([jobs._queue()], connection=conn).work(burst=True)
    assert not (tmp_path / "worker-disk" / ".data_encryption_key").exists()  # no stray key was generated
    monkeypatch.setenv("DATA_ENCRYPTION_KEY", "Zm9yLXRlc3RzLW9ubHktMzItYnl0ZXMta2V5LTAwMDA=")
    monkeypatch.setenv("DATA_DIR", api_data_dir)
    get_settings.cache_clear()
    crypto.reset()
    done = client.get(f"/jobs/{job['id']}").json()
    assert done["status"] == "failed" and done["message"] == "Worker has no encryption key"


def test_one_process_does_not_fail_another_processes_jobs(client, monkeypatch):
    """Feature 35: with several API processes a running job may belong to a sibling; it is left alone."""
    from app.db import session_scope
    from app.models import ParseJob

    with session_scope() as session:
        session.add(ParseJob(id="busy", tenant_id="org_test", filename="a.pdf", status="parsing", extension=".pdf"))
    monkeypatch.setenv("WEB_CONCURRENCY", "2")
    get_settings.cache_clear()
    jobs._recover()
    assert client.get("/jobs/busy").json()["status"] == "parsing"
    monkeypatch.setenv("WEB_CONCURRENCY", "1")
    get_settings.cache_clear()
    jobs._recover()
    assert client.get("/jobs/busy").json()["status"] == "failed"
