"""Feature 26: what the tracing shows for real assessments, and what it costs.

Runs complete assessments of held-out synthetic organisations through the API
(in-process), with tracing on and spans kept in memory:

1. upload the organisation's policy;
2. view the coverage heat map;
3. draft answers from the policy (pre-fill);
4. grade hand-written answers to the questionnaire (rules, then the local
   model for unsure ones);
5. ask the document chat two questions;
6. download the PDF report.

Reports p50 and p95 per stage and per request route, the error rate, spans
per assessment, CPU seconds and local model tokens per assessment, and the
overhead of tracing itself (the same assessment with tracing off).

    python -m cyberai_eval.telemetry_eval --orgs 10 --out reports/telemetry.json
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path

from cyberai_eval.answers import load_answers
from cyberai_eval.paths import HELDOUT_ANSWERS_PATH
from cyberai_eval.systems import API_DIR  # noqa: F401  (puts the API on sys.path)

CHAT_QUESTIONS = ("How often are backups tested?", "Who can approve privileged access?")


def _p(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(q * (len(xs) - 1))))]


def run(n_orgs: int, answers_per_org: int, tracing: bool) -> dict:
    from fastapi.testclient import TestClient
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    from cyberai_eval import synth
    from cyberai_eval.run import SPLITS, SYNTH_DIR

    os.environ.update(
        {
            "AUTH_DISABLED": "1",
            "RATE_LIMIT_PER_MINUTE": "1000000",
            "DATA_DIR": tempfile.mkdtemp(prefix="telemetry-"),
            "ENABLE_TRACING": "1" if tracing else "0",
        }
    )
    from app import telemetry
    from app.config import get_settings

    get_settings.cache_clear()
    exporter = InMemorySpanExporter()
    telemetry._extra_processors[:] = [SimpleSpanProcessor(exporter)] if tracing else []
    telemetry.reset()
    from app.main import app

    first, _, _ = SPLITS["holdout"]
    docs = synth.load_corpus(SYNTH_DIR)[first : first + n_orgs]
    answers = load_answers(HELDOUT_ANSWERS_PATH)
    per_org = []
    status = Counter()
    route_ms: dict[str, list[float]] = defaultdict(list)
    for n, doc in enumerate(docs):
        os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="telemetry-")  # a fresh organisation
        get_settings.cache_clear()
        from app import db
        from app.services import knowledge
        from app.services.retrieval import models

        db.reset()
        knowledge.reset()
        models._caches.cache_clear()  # each organisation starts with cold caches, in both arms
        client = TestClient(app, raise_server_exceptions=False)
        exporter.clear()
        w, cpu = time.perf_counter(), time.process_time()

        def call(route: str, method: str, url: str, client=client, **kw):
            t = time.perf_counter()
            r = getattr(client, method)(url, **kw)
            if method == "get" and url.startswith("/reports/download"):
                _ = r.content
            route_ms[route].append(1000 * (time.perf_counter() - t))
            status[r.status_code // 100] += 1
            return r

        call(
            "/upload", "post", "/upload", files={"file": (f"{doc['doc_id']}.md", doc["text"].encode(), "text/markdown")}
        )
        call("/coverage", "get", "/coverage")
        call("/prefill", "post", "/prefill")
        for r in answers[n * answers_per_org : (n + 1) * answers_per_org]:
            call("/answer", "post", "/answer", json={"question": r["question"], "answer": r["answer"]})
        s = call("/chat/sessions", "post", "/chat/sessions", json={}).json()
        for q in CHAT_QUESTIONS:
            call("/chat/sessions/{id}/messages", "post", f"/chat/sessions/{s['id']}/messages", json={"content": q})
        call("/reports/download/{fmt}", "get", "/reports/download/pdf")
        spans = exporter.get_finished_spans()
        llm = [sp for sp in spans if sp.name.startswith("llm.")]
        per_org.append(
            {
                "seconds": time.perf_counter() - w,
                "cpu_seconds": time.process_time() - cpu,
                "spans": len(spans),
                "llm_calls": len(llm),
                "llm_prompt_tokens": sum(sp.attributes.get("gen_ai.usage.input_tokens", 0) for sp in llm),
                "llm_completion_tokens": sum(sp.attributes.get("gen_ai.usage.output_tokens", 0) for sp in llm),
                "llm_cpu_seconds": sum(sp.attributes.get("cyberai.model_cpu_seconds", 0) for sp in llm),
            }
        )
        print(tracing, n, {k: round(v, 2) for k, v in per_org[-1].items()}, flush=True)
    total = sum(status.values())
    mean = {k: statistics.mean(o[k] for o in per_org) for k in per_org[0]}
    return {
        "tracing": tracing,
        "organisations": n_orgs,
        "answers_per_org": answers_per_org,
        "requests": total,
        "server_error_rate": status[5] / total,
        "client_error_rate": status[4] / total,
        "per_assessment_mean": mean,
        "routes": {
            k: {"n": len(v), "p50_ms": round(_p(v, 0.5)), "p95_ms": round(_p(v, 0.95))} for k, v in route_ms.items()
        },
        "stages": telemetry.stage_summary(),
    }


def span_cost(n: int = 20000) -> dict:
    """CPU microseconds per traced stage (span + metrics), with tracing off and on.

    "On" exports through a BatchSpanProcessor, as in production, to an in-memory exporter (no network).
    """
    from app import telemetry
    from app.config import get_settings
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    out = {}
    for tracing in (False, True, False, True):  # alternated, so warm-up and drift hit both
        os.environ["ENABLE_TRACING"] = "1" if tracing else "0"
        get_settings.cache_clear()
        telemetry._extra_processors[:] = [BatchSpanProcessor(InMemorySpanExporter())] if tracing else []
        telemetry.reset()
        cpu = time.process_time()
        for _ in range(n):
            with telemetry.stage("bench", items=3):
                pass
        out.setdefault("on" if tracing else "off", []).append(1e6 * (time.process_time() - cpu) / n)
    telemetry._extra_processors[:] = []
    return {k: round(min(v), 1) for k, v in out.items()}


MARKERS = ("Zanzibar-7731", "Quokka-2290")  # unique strings in the document and the answer


def export_check() -> dict:
    """Send real spans to a local OTLP/HTTP receiver, through both exporters (collector and Langfuse).

    Checks that spans arrive and decode, that the Langfuse exporter sends its Basic auth header, and that
    no span contains the marker strings planted in the uploaded document and the answer.
    """
    import http.server
    import threading

    from app import db, telemetry
    from app.config import get_settings
    from app.services import knowledge
    from fastapi.testclient import TestClient
    from opentelemetry.proto.collector.trace.v1 import trace_service_pb2

    received: list[dict] = []

    class Receiver(http.server.BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            body = self.rfile.read(int(self.headers["Content-Length"]))
            req = trace_service_pb2.ExportTraceServiceRequest()
            req.ParseFromString(body)
            spans = [sp for rs in req.resource_spans for ss in rs.scope_spans for sp in ss.spans]
            received.append(
                {
                    "path": self.path,
                    "auth": self.headers.get("Authorization", ""),
                    "spans": [sp.name for sp in spans],
                    "leak": any(m.encode() in body for m in MARKERS),
                }
            )
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Receiver)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    os.environ.update(
        {
            "ENABLE_TRACING": "1",
            "AUTH_DISABLED": "1",
            "OTEL_EXPORTER_OTLP_ENDPOINT": url,
            "LANGFUSE_HOST": url,
            "LANGFUSE_PUBLIC_KEY": "pk-test",
            "LANGFUSE_SECRET_KEY": "sk-test",
            "NO_PROXY": "127.0.0.1,localhost",
            "DATA_DIR": tempfile.mkdtemp(prefix="telemetry-export-"),
        }
    )
    get_settings.cache_clear()
    telemetry._extra_processors[:] = []
    telemetry.reset()
    db.reset()
    knowledge.reset()
    from app.main import app

    client = TestClient(app)
    doc = f"Access policy. Access is reviewed quarterly by {MARKERS[0]}. MFA is required for all remote access."
    statuses = [
        client.post("/upload", files={"file": ("policy.md", doc.encode(), "text/markdown")}).status_code,
        client.post(
            "/answer", json={"question": "Is MFA enforced?", "answer": f"{MARKERS[1]} handles it."}
        ).status_code,
    ]
    flushed = telemetry.flush()
    server.shutdown()
    for k in ("OTEL_EXPORTER_OTLP_ENDPOINT", "LANGFUSE_HOST", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"):
        os.environ.pop(k)
    telemetry.reset()
    by_path = {p: [r for r in received if r["path"] == p] for p in {r["path"] for r in received}}
    out = {
        "statuses": statuses,
        "flushed": flushed,
        "endpoints": {
            p: {
                "requests": len(rs),
                "spans": sum(len(r["spans"]) for r in rs),
                "span_names": sorted({n for r in rs for n in r["spans"]}),
                "basic_auth": all(r["auth"].startswith("Basic ") for r in rs),
            }
            for p, rs in sorted(by_path.items())
        },
        "marker_text_in_spans": any(r["leak"] for r in received),
    }
    print(out, flush=True)
    return out


def to_markdown(r: dict) -> str:
    on, off = r["on"], r.get("off")
    m = on["per_assessment_mean"]
    lines = [
        "# Tracing: stage latency, errors and cost per assessment",
        "",
        f"{on['organisations']} held-out organisations, each: upload, coverage, pre-fill, {on['answers_per_org']} graded "
        f"answers, {len(CHAT_QUESTIONS)} chat questions, PDF report. {on['requests']} requests.",
        "",
        f"Server error rate {on['server_error_rate']:.2%}; client errors {on['client_error_rate']:.2%}.",
        "",
        "## Per stage (from the spans' metrics)",
        "",
        "| Stage | Calls | p50 | p95 | Errors |",
        "|---|---|---|---|---|",
    ]
    for name, s in sorted(on["stages"].items(), key=lambda kv: -kv[1]["p95_ms"]):
        lines.append(f"| {name} | {s['calls']} | {s['p50_ms']:.0f} ms | {s['p95_ms']:.0f} ms | {s['errors']} |")
    lines += ["", "## Per request route", "", "| Route | Requests | p50 | p95 |", "|---|---|---|---|"]
    for name, s in sorted(on["routes"].items(), key=lambda kv: -kv[1]["p95_ms"]):
        lines.append(f"| {name} | {s['n']} | {s['p50_ms']:,} ms | {s['p95_ms']:,} ms |")
    lines += [
        "",
        "## Per assessment (mean)",
        "",
        f"- Wall time {m['seconds']:.1f} s; CPU {m['cpu_seconds']:.1f} s (all threads of the API process).",
        f"- {m['spans']:.0f} spans; {m['llm_calls']:.1f} local model calls, {m['llm_prompt_tokens']:.0f} prompt and "
        f"{m['llm_completion_tokens']:.0f} completion tokens, at most {m['llm_cpu_seconds']:.1f} CPU s in the model "
        "(wall time x GRADER_THREADS, an upper bound: llama.cpp's threads are not busy all the time).",
    ]
    for price in r.get("prices", []):
        lines.append(
            f"- At ${price}/vCPU-hour: ${m['cpu_seconds'] * price / 3600:.4f} per assessment "
            f"(at most ${m['llm_cpu_seconds'] * price / 3600:.4f} of it in the model)."
        )
    ec = r.get("export_check")
    if ec:
        lines += ["", "## Export to a collector and to Langfuse", ""]
        for path, e in ec["endpoints"].items():
            who = "Langfuse" if "public/otel" in path else "OTLP collector"
            lines.append(
                f"- {who} (`{path}`): {e['requests']} requests, {e['spans']} spans "
                f"({', '.join(e['span_names'])}); Basic auth header: {'yes' if e['basic_auth'] else 'no'}."
            )
        lines.append(
            "- Text planted in the uploaded document and the answer appears in an exported span: "
            f"{'YES' if ec['marker_text_in_spans'] else 'no'}."
        )
    sc = r.get("span_cost")
    if sc:
        extra = (sc["on"] - sc["off"]) * m["spans"] / 1e6
        lines += [
            "",
            "## Overhead of tracing",
            "",
            f"One traced stage costs {sc['off']:.0f} µs of CPU with tracing off (metrics only) and {sc['on']:.0f} µs "
            f"with tracing on: {extra:.2f} s for the {m['spans']:.0f} spans of an assessment "
            f"({extra / m['cpu_seconds']:.3%} of its CPU).",
        ]
    if off:
        mo = off["per_assessment_mean"]
        lines += [
            "",
            f"End to end, CPU per assessment was {mo['cpu_seconds']:.1f} s with tracing off and "
            f"{m['cpu_seconds']:.1f} s on ({(m['cpu_seconds'] / mo['cpu_seconds'] - 1):+.1%}); the arms ran one after "
            "the other, so this difference also contains run order and is not the cost of tracing.",
        ]
    return "\n".join(lines) + "\n"


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--orgs", type=int, default=10)
    p.add_argument("--answers", type=int, default=10)
    p.add_argument("--price", type=float, action="append", default=[], help="example $ per vCPU-hour (repeatable)")
    p.add_argument("--no-overhead", action="store_true", help="skip the tracing-off comparison")
    p.add_argument("--span-cost-only", action="store_true", help="add the span cost to an existing --out report")
    p.add_argument("--export-check-only", action="store_true", help="add the export check to an existing --out report")
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    if a.span_cost_only or a.export_check_only:
        old = json.loads(a.out.read_text())
        if a.span_cost_only:
            old["span_cost"] = span_cost()
        if a.export_check_only:
            old["export_check"] = export_check()
        md = to_markdown(old)
        print(md)
        a.out.write_text(json.dumps(old, indent=2) + "\n")
        a.out.with_suffix(".md").write_text(md)
        return
    run(1, a.answers, tracing=False)  # warm-up (model loading), not counted
    report = {"on": run(a.orgs, a.answers, tracing=True), "prices": a.price, "span_cost": span_cost()}
    if not a.no_overhead:
        report["off"] = run(a.orgs, a.answers, tracing=False)
    report["export_check"] = export_check()
    md = to_markdown(report)
    print(md)
    if a.out:
        a.out.write_text(json.dumps(report, indent=2) + "\n")
        a.out.with_suffix(".md").write_text(md)


if __name__ == "__main__":
    main()
