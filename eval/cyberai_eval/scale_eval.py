"""Feature 35: search throughput with 1, 2 and 4 API processes, and whether /metrics stays right.

Each arm starts the API with ``python -m app.serve`` and ``WEB_CONCURRENCY=n``,
uploads the same held-out documents, warms every process up (each loads the
models and builds its index once), then sends the same number of distinct
searches (hybrid search with reranking, caches off) at a fixed concurrency.

The "before" arm runs two processes the way plain ``uvicorn --workers 2`` would,
without the shared metrics directory: /metrics then shows only the requests of
whichever process answers the scrape. Every arm reports the share of sent
searches that /metrics counted.

    python -m cyberai_eval.scale_eval --requests 240 --concurrency 8 --out reports/scaling.json
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from cyberai_eval.perf_eval import _free_port, _heldout_docs, _machine, _queries, _searches
from cyberai_eval.systems import API_DIR

TOKEN = "scale-eval-metrics-token"  # noqa: S105  (a throwaway token for a local benchmark)


class _Api:
    def __init__(self, workers: int, shared_metrics: bool) -> None:
        import httpx

        self.port = _free_port()
        data = tempfile.mkdtemp(prefix="scale-")
        env = {
            **os.environ,
            "AUTH_DISABLED": "1",
            "RATE_LIMIT_PER_MINUTE": "1000000",
            "DATA_DIR": data,
            "WEB_CONCURRENCY": str(workers),
            "PORT": str(self.port),
            "HOST": "127.0.0.1",
            "LOG_LEVEL": "warning",
            "METRICS_TOKEN": TOKEN,
            "EMBED_CACHE_SIZE": "0",
            "RERANK_CACHE_SIZE": "0",
            "GRADE_CACHE_SIZE": "0",
            "PYTHONPATH": str(API_DIR),
            "NO_PROXY": "127.0.0.1,localhost",
        }
        env.pop("REDIS_URL", None)
        env.pop("PROMETHEUS_MULTIPROC_DIR", None)
        if shared_metrics:
            cmd = [sys.executable, "-m", "app.serve"]
            env["PROMETHEUS_MULTIPROC_DIR"] = tempfile.mkdtemp(prefix="scale-metrics-")
        else:  # before feature 35: plain uvicorn workers, each with its own metrics
            cmd = [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(self.port), "--workers", str(workers)]
            cmd += ["--log-level", "warning"]
        self.proc = subprocess.Popen(cmd, cwd=API_DIR, env=env)
        self.http = httpx.Client(base_url=f"http://127.0.0.1:{self.port}", timeout=600, trust_env=False)
        for _ in range(900):
            try:
                if self.http.get("/health").status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(0.2)
        raise RuntimeError("API did not start")

    def searches_counted(self) -> float:
        text = self.http.get("/metrics", headers={"Authorization": f"Bearer {TOKEN}"}).text
        return sum(
            float(line.rsplit(" ", 1)[1])
            for line in text.splitlines()
            if line.startswith("cyberai_http_requests_total{") and 'route="/search"' in line and 'status="200"' in line
        )

    def close(self) -> None:
        self.proc.terminate()
        try:
            self.proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def arm(workers: int, shared_metrics: bool, docs: list[dict], n: int, concurrency: int) -> dict:
    api = _Api(workers, shared_metrics)
    try:
        for d in docs:
            r = api.http.post("/upload", files={"file": (f"{d['doc_id']}.md", d["text"].encode(), "text/markdown")})
            assert r.status_code == 200, r.text
        warm = _searches(api, _queries(docs, 6 * workers, part=0), concurrency)  # every process loads its models
        result = _searches(api, _queries(docs, n, part=1), concurrency)
        sent = warm["requests"] - warm["errors"] + result["requests"] - result["errors"]
        result["metrics_counted_share"] = round(api.searches_counted() / sent, 3)
        return result
    finally:
        api.close()


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--requests", type=int, default=240)
    p.add_argument("--concurrency", type=int, default=8)
    p.add_argument("--workers", type=int, nargs="+", default=[1, 2, 4])
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    docs = _heldout_docs(4)
    report = {"machine": _machine(), "requests": args.requests, "concurrency": args.concurrency, "arms": {}}
    arms = [("uvicorn --workers 2 (before)", 2, False)] + [(f"app.serve x{w}", w, True) for w in args.workers]
    for name, workers, shared in arms:
        report["arms"][name] = {"processes": workers, **arm(workers, shared, docs, args.requests, args.concurrency)}
        print(name, report["arms"][name], flush=True)
    if args.out:
        args.out.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
