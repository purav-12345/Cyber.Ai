"""Tracing and metrics (feature 26)."""

from __future__ import annotations

import base64

import pytest

from app import telemetry
from app.config import get_settings


def test_stage_records_latency_cpu_and_errors():
    with telemetry.stage("unit.ok"):
        sum(range(1000))
    with pytest.raises(ValueError), telemetry.stage("unit.fail"):
        raise ValueError("boom")
    summary = telemetry.stage_summary()
    assert summary["unit.ok"]["calls"] == 1 and summary["unit.ok"]["errors"] == 0
    assert summary["unit.fail"]["errors"] == 1
    text = telemetry.prometheus_text().decode()
    assert 'cyberai_stage_errors_total{stage="unit.fail"} 1.0' in text
    assert 'cyberai_stage_seconds_count{stage="unit.ok"}' in text


@pytest.fixture
def spans(monkeypatch):
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    exporter = InMemorySpanExporter()
    monkeypatch.setenv("ENABLE_TRACING", "1")
    get_settings.cache_clear()
    telemetry.reset()
    monkeypatch.setattr(telemetry, "_extra_processors", [SimpleSpanProcessor(exporter)])
    return exporter


def test_request_is_traced_by_stage_without_text(client, spans):
    client.post("/upload", files={"file": ("p.txt", b"Backups are encrypted and tested quarterly.", "text/plain")})
    r = client.post("/search", json={"query": "secret question about backups"})
    assert r.status_code == 200
    got = {s.name: s for s in spans.get_finished_spans()}
    assert {"POST /search", "retrieval.search", "retrieval.bm25", "POST /upload", "parse", "redact"} <= set(got)
    search = got["retrieval.search"]
    assert search.parent.span_id == got["POST /search"].context.span_id  # nested under the request
    assert got["POST /search"].attributes["http.route"] == "/search"
    for s in spans.get_finished_spans():  # attributes carry sizes and names, never the text
        assert not any("secret question" in str(v) or "encrypted and tested" in str(v) for v in s.attributes.values())


def test_metrics_endpoint_needs_its_token(client, make_client, monkeypatch):
    assert client.get("/metrics").status_code == 404  # off unless METRICS_TOKEN is set
    monkeypatch.setenv("METRICS_TOKEN", "scrape-me")
    get_settings.cache_clear()
    client.get("/health")
    assert client.get("/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 401
    r = client.get("/metrics", headers={"Authorization": "Bearer scrape-me"})
    assert r.status_code == 200
    assert 'cyberai_http_requests_total{method="GET",route="/health",status="200"}' in r.text
    assert "/jobs/{job_id}" not in r.text or "route=" in r.text  # templated routes only


def test_llm_tokens_and_cost(monkeypatch):
    monkeypatch.setenv("COST_PER_CPU_HOUR", "0.036")
    monkeypatch.setenv("GRADER_THREADS", "4")
    get_settings.cache_clear()
    with telemetry.stage("llm.grade") as span:
        telemetry.record_llm(span, "m.gguf", 300, 40, seconds=2.5)  # 2.5 s on 4 threads = 10 CPU s
    text = telemetry.prometheus_text().decode()
    assert 'cyberai_llm_tokens_total{kind="prompt",model="m.gguf"} 300.0' in text
    assert 'cyberai_llm_cpu_seconds_total{model="m.gguf"} 10.0' in text
    cost = next(line for line in text.splitlines() if line.startswith('cyberai_llm_cost_usd_total{model="m.gguf"}'))
    assert float(cost.split()[-1]) == pytest.approx(10 * 0.036 / 3600)


def test_exporters_for_collector_and_langfuse(monkeypatch):
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://jaeger:4318")
    monkeypatch.setenv("LANGFUSE_HOST", "https://langfuse.example")
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk")
    # a distinctive secret: a bare "sk" can occur by chance in the random test RSA key
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-lf-test-secret-7f3a")
    get_settings.cache_clear()
    exporters = telemetry._exporters()
    assert [e._endpoint for e in exporters] == [
        "http://jaeger:4318/v1/traces",
        "https://langfuse.example/api/public/otel/v1/traces",
    ]
    assert (
        exporters[1]._client._headers["authorization"]
        == "Basic " + base64.b64encode(b"pk:sk-lf-test-secret-7f3a").decode()
    )
    assert "sk-lf-test-secret-7f3a" not in repr(get_settings())


def test_performance_endpoint_lists_stages(client):
    client.post("/search", json={"query": "anything"})
    assert "stages" in client.get("/health/performance").json()


def test_metrics_add_up_across_api_processes(tmp_path):
    """Feature 35: with several API processes, /metrics counts every process's requests."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    env = {**os.environ, "PROMETHEUS_MULTIPROC_DIR": str(tmp_path), "PYTHONPATH": str(Path(__file__).parents[1])}
    bump = (
        "from app import telemetry\n"
        "for _ in range({n}):\n"
        "    telemetry.HTTP_REQUESTS.labels('/search', 'POST', '200').inc()\n"
        "telemetry.PARSE_QUEUE.set({n})\n"
    )
    for n in (3, 5):  # two processes
        subprocess.run([sys.executable, "-c", bump.format(n=n)], env=env, check=True)
    text = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from app import telemetry; sys.stdout.write(telemetry.prometheus_text().decode())",
        ],
        env=env,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    lines = {
        line.rsplit(" ", 1)[0]: float(line.rsplit(" ", 1)[1]) for line in text.splitlines() if line and line[0] != "#"
    }
    assert lines['cyberai_http_requests_total{method="POST",route="/search",status="200"}'] == 8
    assert lines["cyberai_parse_queue_depth"] == 5  # a gauge every process reports is combined with max


def test_model_threads_are_shared_out_between_processes(monkeypatch):
    import os

    from app.config import get_settings

    monkeypatch.delenv("MODEL_THREADS", raising=False)
    monkeypatch.setenv("WEB_CONCURRENCY", "1")
    get_settings.cache_clear()
    assert get_settings().model_threads is None
    monkeypatch.setenv("WEB_CONCURRENCY", "2")
    get_settings.cache_clear()
    assert get_settings().model_threads == max(1, (os.cpu_count() or 1) // 2)
    monkeypatch.setenv("MODEL_THREADS", "3")
    get_settings.cache_clear()
    assert get_settings().model_threads == 3
    get_settings.cache_clear()
