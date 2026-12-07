"""Background parsing jobs with progress (feature 19).

Large or scanned documents can take minutes to parse (OCR runs page by page).
``submit`` stores the job and returns at once; a small in-process worker pool
(``PARSE_WORKERS``) parses and indexes the document and records progress, which
the client polls at ``GET /jobs/{id}``. Jobs that were queued or running when
the server stopped are marked failed on the next start, so nothing stays
"parsing" forever.

With ``JOB_QUEUE=rq`` (feature 23) jobs go to a Redis queue instead and a
separate worker process parses them (``rq worker parsing``; the ``worker``
service in docker-compose.yml), so parsing and OCR never compete with API
requests for CPU and more workers can be added. Queued jobs survive an API
restart, so they are not marked failed.

The job carries identifiers only. Since feature 34 the worker gets the upload
from Redis as the same ciphertext the API stored on disk (``JOB_PAYLOAD=redis``,
the default): it is readable only with ``DATA_ENCRYPTION_KEY``, expires after
``JOB_PAYLOAD_TTL`` and is deleted once the job ends. Workers therefore share
nothing with the API but Redis and the database, and can run on other machines.
``JOB_PAYLOAD=volume`` keeps the feature 23 behaviour (the worker reads the file
from a data volume shared with the API).
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime

from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope

logger = logging.getLogger(__name__)

_executor: ThreadPoolExecutor | None = None
_futures: dict[str, Future] = {}
_lock = threading.Lock()
_recovered = False


def _pool() -> ThreadPoolExecutor:
    global _executor, _recovered
    with _lock:
        if not _recovered:
            _recover()
            _recovered = True
        if _executor is None:
            _executor = ThreadPoolExecutor(max_workers=get_settings().parse_workers, thread_name_prefix="parse")
        return _executor


def _recover() -> None:
    from app.models import ParseJob

    if get_settings().web_concurrency > 1:
        # Another API process may be parsing these jobs right now (feature 35): only a single process can tell
        # that a job was interrupted. Run several processes with JOB_QUEUE=rq.
        logger.warning("WEB_CONCURRENCY > 1 with JOB_QUEUE=thread: interrupted jobs are not marked failed")
        return

    with session_scope() as session:
        for job in session.scalars(select(ParseJob).where(ParseJob.status.in_(("queued", "parsing", "indexing")))):
            job.status, job.message, job.finished_at = "failed", "Interrupted by a server restart", datetime.now(UTC)


def _update(job_id: str, **fields) -> None:
    from app.models import ParseJob

    with session_scope() as session:
        job = session.get(ParseJob, job_id)
        for k, v in fields.items():
            setattr(job, k, v)


QUEUE_NAME = "parsing"
PAYLOAD_PREFIX = "cyberai:upload:"


def _redis():
    from redis import Redis

    url = get_settings().redis_url
    if not url:
        raise RuntimeError("JOB_QUEUE=rq needs REDIS_URL")
    return Redis.from_url(url)


def _queue():
    from rq import Queue

    return Queue(QUEUE_NAME, connection=_redis())


def queue_stats() -> dict:
    """Backend and, for the Redis queue, how many jobs wait and how many workers listen."""
    backend = get_settings().job_queue
    if backend != "rq":
        return {"backend": "thread", "workers": get_settings().parse_workers}
    from rq import Worker

    q = _queue()
    stats = {"backend": "rq", "queued": q.count, "workers": len(Worker.all(queue=q))}
    from app import telemetry

    telemetry.PARSE_QUEUE.set(stats["queued"])
    telemetry.PARSE_WORKERS.set(stats["workers"])
    return stats


def run_queued(job_id: str, tenant_id: str, upload_id: str, name: str, extension: str, path: str) -> None:
    """Entry point for the RQ worker: decrypt the stored upload (``path`` is relative to DATA_DIR) and parse it."""
    from app.services import crypto

    root = get_settings().data_dir.resolve()
    full = (root / path).resolve()
    try:
        if not full.is_relative_to(root):  # only files under the data directory, whatever Redis holds
            raise ValueError("path outside the data directory")
        content = crypto.decrypt(full.read_bytes())
    except Exception:
        logger.exception("parse job %s: stored upload unreadable", job_id)
        _update(job_id, status="failed", message="Stored upload unreadable", finished_at=datetime.now(UTC))
        return
    _run(job_id, tenant_id, upload_id, name, extension, content, full)


def run_payload(job_id: str, tenant_id: str, upload_id: str, name: str, extension: str, key: str) -> None:
    """Entry point for the RQ worker when the encrypted upload travels in Redis (feature 34)."""
    from app.services import crypto

    conn = _redis()
    try:
        if not key.startswith(PAYLOAD_PREFIX):  # only upload payloads, whatever the job holds
            raise ValueError("not an upload payload")
        if not crypto.key_available():  # a fresh development key could never decrypt the API's files
            logger.error("parse job %s: this worker has no DATA_ENCRYPTION_KEY (set the API's key)", job_id)
            _update(job_id, status="failed", message="Worker has no encryption key", finished_at=datetime.now(UTC))
            return
        blob = conn.get(key)
        if blob is None:
            raise LookupError("payload expired or missing")
        content = crypto.decrypt(blob)
    except Exception:
        logger.exception("parse job %s: upload payload unreadable", job_id)
        _update(job_id, status="failed", message="Stored upload unreadable", finished_at=datetime.now(UTC))
        return
    try:
        _run(job_id, tenant_id, upload_id, name, extension, content, None)
    finally:
        conn.delete(key)


def _run(job_id: str, tenant_id: str, upload_id: str, name: str, extension: str, content: bytes, path) -> None:
    from app.services import knowledge, parsing

    last = [0.0]

    def progress(fraction: float, message: str) -> None:
        now = time.monotonic()
        if now - last[0] >= 0.5:  # at most two writes a second
            last[0] = now
            _update(job_id, progress=round(0.05 + 0.85 * fraction, 3), message=message[:200])

    try:
        _update(job_id, status="parsing", progress=0.05, message="Extracting text")
        parsed = parsing.parse(content, extension, progress=progress)
        _update(job_id, status="indexing", progress=0.9, message="Indexing for search")
        doc = knowledge.add_document(tenant_id, upload_id, name, extension, len(content), parsed)
        _update(
            job_id,
            status="done",
            progress=1.0,
            message=f"{doc.chunks} passages indexed",
            document_id=doc.id,
            parser=doc.parser,
            finished_at=datetime.now(UTC),
        )
    except Exception as exc:
        if path is not None:  # a worker without the data volume cannot remove the API's copy
            path.unlink(missing_ok=True)
        detail = str(exc) if isinstance(exc, parsing.ParseError) else "Parsing failed"
        if not isinstance(exc, parsing.ParseError):
            logger.exception("parse job %s failed", job_id)
        _update(job_id, status="failed", message=detail[:200], finished_at=datetime.now(UTC))


def submit(tenant_id: str, stored, name: str, extension: str, content: bytes) -> dict:
    from app.models import ParseJob

    use_rq = get_settings().job_queue == "rq"
    pool = None if use_rq else _pool()  # first use marks interrupted jobs failed, so start it before queueing
    job_id = uuid.uuid4().hex
    with session_scope() as session:
        session.add(
            ParseJob(id=job_id, tenant_id=tenant_id, filename=name, status="queued", extension=extension, message="")
        )
    if use_rq:
        settings = get_settings()
        options = {"job_id": job_id, "job_timeout": 3600, "result_ttl": 0, "failure_ttl": 86400}
        if settings.job_payload == "redis":
            key = f"{PAYLOAD_PREFIX}{job_id}"
            # The ciphertext as stored on disk: Redis never holds the document readable.
            _redis().set(key, stored.path.read_bytes(), ex=settings.job_payload_ttl)
            _queue().enqueue(run_payload, job_id, tenant_id, stored.id, name, extension, key, **options)
        else:
            path = str(stored.path.resolve().relative_to(settings.data_dir.resolve()))
            _queue().enqueue(run_queued, job_id, tenant_id, stored.id, name, extension, path, **options)
    else:
        _futures[job_id] = pool.submit(_run, job_id, tenant_id, stored.id, name, extension, content, stored.path)
    return get(tenant_id, job_id)


def record(tenant_id: str, name: str, extension: str, status: str, **fields) -> None:
    """Record a document parsed during the upload request, so success rates cover every upload."""
    from app.models import ParseJob

    with session_scope() as session:
        session.add(
            ParseJob(
                id=uuid.uuid4().hex,
                tenant_id=tenant_id,
                filename=name,
                extension=extension,
                status=status,
                progress=1.0,
                message=fields.pop("message", "")[:200],
                finished_at=datetime.now(UTC),
                **fields,
            )
        )


def _dict(job) -> dict:
    return {
        "id": job.id,
        "filename": job.filename,
        "status": job.status,
        "progress": job.progress,
        "message": job.message,
        "document_id": job.document_id,
        "parser": job.parser,
        "created_at": job.created_at.isoformat(),
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
    }


def get(tenant_id: str, job_id: str) -> dict | None:
    from app.models import ParseJob

    with session_scope() as session:
        job = session.get(ParseJob, job_id)
        return _dict(job) if job is not None and job.tenant_id == tenant_id else None


def list_jobs(tenant_id: str, limit: int = 50) -> list[dict]:
    from app.models import ParseJob

    with session_scope() as session:
        rows = session.scalars(
            select(ParseJob).where(ParseJob.tenant_id == tenant_id).order_by(ParseJob.created_at.desc()).limit(limit)
        )
        return [_dict(j) for j in rows]


def metrics(tenant_id: str) -> dict:
    """Share of documents parsed successfully, per file type."""
    from app.models import ParseJob

    with session_scope() as session:
        rows = session.scalars(
            select(ParseJob).where(ParseJob.tenant_id == tenant_id, ParseJob.status.in_(("done", "failed")))
        ).all()
    by: dict[str, list[bool]] = {}
    for j in rows:
        by.setdefault(j.extension, []).append(j.status == "done")
    return {
        "finished": len(rows),
        "success_rate": round(sum(sum(v) for v in by.values()) / len(rows), 3) if rows else None,
        "by_type": {k: {"documents": len(v), "success_rate": round(sum(v) / len(v), 3)} for k, v in sorted(by.items())},
    }


def wait(job_id: str, timeout: float = 60) -> None:
    """Block until a job finishes (tests and scripts)."""
    future = _futures.get(job_id)
    if future is not None:
        future.result(timeout=timeout)


def reset() -> None:
    global _executor, _recovered
    with _lock:
        if _executor is not None:
            _executor.shutdown(wait=True)
        _executor = None
        _recovered = False
        _futures.clear()
