"""Tracing and monitoring (feature 26).

Every request and every expensive step inside it (parsing, redaction, the
injection scan, embedding, BM25, dense search, reranking, grading, local model
calls) is recorded twice:

* **Metrics** (always on, in-process, Prometheus format at ``GET /metrics``):
  request count and latency per route and status, latency and CPU seconds per
  stage, errors per stage, and tokens and cost of local model calls. The
  Grafana dashboard and alert rules in ``ops/`` read these.
* **Traces** (``ENABLE_TRACING``): OpenTelemetry spans with the same names and
  attributes, exported over OTLP/HTTP to any collector
  (``OTEL_EXPORTER_OTLP_ENDPOINT``; Jaeger in the ``monitoring`` compose
  profile) and/or to Langfuse (``LANGFUSE_HOST`` with ``LANGFUSE_PUBLIC_KEY``
  and ``LANGFUSE_SECRET_KEY``), which shows model calls as generations with
  their tokens and cost.

Attributes never carry document text, answers or prompts: only sizes, counts,
model names, labels and timings.

Cost: the models run locally, so a model call costs the CPU time it uses.
``COST_PER_CPU_HOUR`` (default 0, i.e. not set) turns CPU seconds into money;
set it to what one vCPU-hour costs you.
"""

from __future__ import annotations

import base64
import logging
import os
import threading
import time
from collections import defaultdict, deque
from contextlib import contextmanager
from functools import lru_cache

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest

from app.config import get_settings

logger = logging.getLogger(__name__)

REGISTRY = CollectorRegistry()
_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120)
HTTP_REQUESTS = Counter(
    "cyberai_http_requests_total", "HTTP requests", ["route", "method", "status"], registry=REGISTRY
)
HTTP_SECONDS = Histogram(
    "cyberai_http_request_seconds", "HTTP request latency", ["route", "method"], buckets=_BUCKETS, registry=REGISTRY
)
STAGE_SECONDS = Histogram("cyberai_stage_seconds", "Latency per stage", ["stage"], buckets=_BUCKETS, registry=REGISTRY)
STAGE_CPU = Counter("cyberai_stage_cpu_seconds_total", "CPU seconds per stage", ["stage"], registry=REGISTRY)
STAGE_ERRORS = Counter("cyberai_stage_errors_total", "Errors per stage", ["stage"], registry=REGISTRY)
LLM_TOKENS = Counter("cyberai_llm_tokens_total", "Local model tokens", ["model", "kind"], registry=REGISTRY)
LLM_CPU = Counter(
    "cyberai_llm_cpu_seconds_total",
    "Local model CPU seconds, upper bound (wall time x GRADER_THREADS)",
    ["model"],
    registry=REGISTRY,
)
LLM_COST = Counter(
    "cyberai_llm_cost_usd_total", "Local model cost (CPU time x COST_PER_CPU_HOUR)", ["model"], registry=REGISTRY
)
REVIEW_DECISIONS = Counter(
    "cyberai_review_decisions_total",
    "Reviewer decisions on AI grades (feature 29): accepted or overridden, per grading model and AI label",
    ["model", "ai_label", "decision"],
    registry=REGISTRY,
)
SHADOW_GRADES = Counter(
    "cyberai_shadow_grades_total",
    "Shadow grades (feature 30) per production and challenger model: agree yes/no, or error",
    ["production_model", "shadow_model", "agree"],
    registry=REGISTRY,
)
# Feature 34: the parsing queue, refreshed whenever /metrics is scraped.
PARSE_QUEUE = Gauge(
    "cyberai_parse_queue_depth", "Parse jobs waiting in the Redis queue", registry=REGISTRY, multiprocess_mode="max"
)
PARSE_WORKERS = Gauge(
    "cyberai_parse_workers", "Workers listening on the parse queue", registry=REGISTRY, multiprocess_mode="max"
)
SHADOW_DROPPED = Counter(
    "cyberai_shadow_dropped_total", "Shadow grades not queued because the queue was full", registry=REGISTRY
)

# Exact recent percentiles per stage for /health/performance and the evaluation (Prometheus histograms
# only give bucketed estimates).
_recent: dict[str, deque] = defaultdict(lambda: deque(maxlen=2000))
_errors: dict[str, int] = defaultdict(int)
_lock = threading.Lock()


@lru_cache(maxsize=1)
def tracer():
    """The OpenTelemetry tracer: a real one when ENABLE_TRACING is on, a no-op otherwise."""
    from opentelemetry import trace

    settings = get_settings()
    if not settings.enable_tracing:
        return trace.NoOpTracer()
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(resource=Resource.create({"service.name": settings.otel_service_name}))
    for exporter in _exporters():
        provider.add_span_processor(BatchSpanProcessor(exporter))
    for processor in _extra_processors:
        provider.add_span_processor(processor)
    return provider.get_tracer("cyberai")


_extra_processors: list = []  # tests and the evaluation add in-memory processors here


def _exporters() -> list:
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

    settings = get_settings()
    out = []
    if settings.otlp_endpoint:
        out.append(OTLPSpanExporter(endpoint=settings.otlp_endpoint.rstrip("/") + "/v1/traces"))
    if settings.langfuse_host and settings.langfuse_public_key and settings.langfuse_secret_key:
        token = base64.b64encode(f"{settings.langfuse_public_key}:{settings.langfuse_secret_key}".encode()).decode()
        out.append(
            OTLPSpanExporter(
                endpoint=settings.langfuse_host.rstrip("/") + "/api/public/otel/v1/traces",
                headers={"Authorization": f"Basic {token}"},
            )
        )
    return out


@contextmanager
def stage(name: str, current: bool = True, **attributes):
    """Time a step: a span (when tracing is on) plus latency, CPU and error metrics (always).

    ``current=False`` for steps inside generators (streamed chat): the span is not made the current
    context, which could otherwise leak into the code consuming the stream.
    """
    started, cpu = time.perf_counter(), time.thread_time()
    if current:
        cm = tracer().start_as_current_span(name)
    else:
        cm = _detached(name)
    with cm as span:
        for k, v in attributes.items():
            if v is not None:
                span.set_attribute(k, v)
        try:
            yield span
        except Exception as exc:
            STAGE_ERRORS.labels(name).inc()
            with _lock:
                _errors[name] += 1
            span.record_exception(exc)
            from opentelemetry.trace import Status, StatusCode

            span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
            raise
        finally:
            seconds = time.perf_counter() - started
            cpu_seconds = time.thread_time() - cpu
            STAGE_SECONDS.labels(name).observe(seconds)
            STAGE_CPU.labels(name).inc(cpu_seconds)
            span.set_attribute("cyberai.cpu_seconds", round(cpu_seconds, 4))
            with _lock:
                _recent[name].append(seconds)


@contextmanager
def _detached(name: str):
    span = tracer().start_span(name)
    try:
        yield span
    finally:
        span.end()


def record_llm(span, model: str, prompt_tokens: int, completion_tokens: int, seconds: float) -> None:
    """Tokens and cost of one local model call, as metrics and as gen_ai.* span attributes (Langfuse).

    llama.cpp runs a call on GRADER_THREADS threads, so the CPU a call uses is at most its wall time x
    GRADER_THREADS (measured: 9.0 CPU s for a 2.8 s grade with 4 threads, i.e. 80% of that bound). This
    upper bound is what is recorded; the calling thread's own CPU time would count only about a third.
    """
    cpu_seconds = seconds * get_settings().grader_threads
    LLM_TOKENS.labels(model, "prompt").inc(prompt_tokens)
    LLM_TOKENS.labels(model, "completion").inc(completion_tokens)
    LLM_CPU.labels(model).inc(cpu_seconds)
    cost = cpu_seconds * get_settings().cost_per_cpu_hour / 3600
    LLM_COST.labels(model).inc(cost)
    span.set_attribute("gen_ai.system", "llama.cpp")
    span.set_attribute("gen_ai.request.model", model)
    span.set_attribute("gen_ai.usage.input_tokens", prompt_tokens)
    span.set_attribute("gen_ai.usage.output_tokens", completion_tokens)
    span.set_attribute("cyberai.model_cpu_seconds", round(cpu_seconds, 3))
    span.set_attribute("cyberai.cost_usd", round(cost, 8))


def count_tokens(model, texts: list[str]) -> int:
    """Prompt tokens for the metrics; 0 if the model cannot tokenize (counting must never break a call)."""
    try:
        return sum(len(model.tokenize(t.encode(), add_bos=False)) for t in texts)
    except Exception:  # noqa: BLE001
        return 0


def record_request(route: str, method: str, status: int, seconds: float) -> None:
    HTTP_REQUESTS.labels(route, method, str(status)).inc()
    HTTP_SECONDS.labels(route, method).observe(seconds)


def _pct(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(q * (len(xs) - 1))))]


def stage_summary() -> dict:
    """Exact p50 and p95 over each stage's most recent 2,000 calls, and error counts."""
    with _lock:
        snap = {k: list(v) for k, v in _recent.items()}
        errors = dict(_errors)
    return {
        name: {
            "calls": len(xs),
            "p50_ms": round(1000 * _pct(xs, 0.5), 1),
            "p95_ms": round(1000 * _pct(xs, 0.95), 1),
            "errors": errors.get(name, 0),
        }
        for name, xs in sorted(snap.items())
        if xs
    }


def prometheus_text() -> bytes:
    """Metrics of this process or, with several API processes (feature 35), of all of them.

    app/serve.py sets PROMETHEUS_MULTIPROC_DIR before the processes start; each one then writes its
    counters and histograms to files there, and whichever process answers the scrape adds them up.
    """
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        from prometheus_client import multiprocess

        registry = CollectorRegistry()
        multiprocess.MultiProcessCollector(registry)
        return generate_latest(registry)
    return generate_latest(REGISTRY)


def flush(timeout_ms: int = 5000) -> bool:
    """Send spans still waiting in the batch processors (called at shutdown, so the last ones are not lost)."""
    if not tracer.cache_info().currsize:
        return True
    processor = getattr(tracer(), "span_processor", None)  # absent on the no-op tracer
    return processor.force_flush(timeout_ms) if processor is not None else True


def reset() -> None:
    tracer.cache_clear()
    with _lock:
        _recent.clear()
        _errors.clear()


def traced(name: str, attrs=None):
    """Decorator form of :func:`stage`. ``attrs(*args, **kwargs)`` returns span attributes (sizes, never text)."""
    import functools

    def wrap(fn):
        @functools.wraps(fn)
        def inner(*args, **kwargs):
            with stage(name, **(attrs(*args, **kwargs) if attrs else {})):
                return fn(*args, **kwargs)

        return inner

    return wrap
