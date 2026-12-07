"""Feature 34: can a parse worker run without the API's disk?

The API (uvicorn) and one RQ worker run in their own processes, with a Redis
server and one database. Scanned PDFs (two OCR pages each) are uploaded with
``background=true`` and the jobs are polled to the end. Three arms:

* ``volume, shared disk``: feature 23. The worker reads the encrypted upload from
  the API's ``DATA_DIR``, which it shares.
* ``volume, own disk``: the same code with the worker on another machine (its own,
  empty ``DATA_DIR``). Every job should fail: the file is not there.
* ``redis, own disk``: feature 34. The encrypted upload comes with the job.

Per arm: jobs done and failed, upload request latency, time from upload to
"done", and the largest payload held in Redis.

    python -m cyberai_eval.worker_eval --jobs 8 --out reports/workers.json
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from cyberai_eval.perf_eval import _free_port, _heldout_docs, _machine, _scan_pdf
from cyberai_eval.systems import API_DIR

KEY = "Zm9yLXRlc3RzLW9ubHktMzItYnl0ZXMta2V5LTAwMDA="  # a throwaway key, for this benchmark only


def arm(payload: str, own_disk: bool, scan: bytes, n_jobs: int) -> dict:
    import httpx
    import redis

    api_data = tempfile.mkdtemp(prefix="workers-api-")
    worker_data = tempfile.mkdtemp(prefix="workers-worker-") if own_disk else api_data
    rport, port = _free_port(), _free_port()
    base = {
        **os.environ,
        "AUTH_DISABLED": "1",
        "RATE_LIMIT_PER_MINUTE": "1000000",
        "JOB_QUEUE": "rq",
        "JOB_PAYLOAD": payload,
        "REDIS_URL": f"redis://127.0.0.1:{rport}/0",
        "DATABASE_URL": f"sqlite:///{api_data}/cyberai.db",  # the one database both reach
        "DATA_ENCRYPTION_KEY": KEY,
        "PYTHONPATH": str(API_DIR),
        "NO_PROXY": "127.0.0.1,localhost",
    }
    procs = [
        subprocess.Popen(
            ["redis-server", "--port", str(rport), "--save", "", "--appendonly", "no"], stdout=subprocess.DEVNULL
        )
    ]
    time.sleep(0.5)
    conn = redis.Redis(port=rport)
    try:
        procs.append(
            subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port), "--log-level", "warning"],
                cwd=API_DIR,
                env={**base, "DATA_DIR": api_data},
            )
        )
        procs.append(
            subprocess.Popen(
                [str(Path(sys.executable).with_name("rq")), "worker", "parsing", "--url", base["REDIS_URL"]],
                cwd=API_DIR,
                env={**base, "DATA_DIR": worker_data},
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        )
        http = httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=600, trust_env=False)
        for _ in range(600):
            try:
                if http.get("/health").status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.2)
        uploads, totals, statuses, messages, payload_bytes = [], [], [], set(), 0
        for _ in range(n_jobs):
            t = time.perf_counter()
            r = http.post("/upload", params={"background": True}, files={"file": ("scan.pdf", scan, "application/pdf")})
            uploads.append(time.perf_counter() - t)
            job = r.json()["job"]
            payload_bytes = max(payload_bytes, conn.strlen(f"cyberai:upload:{job['id']}"))
            while (j := http.get(f"/jobs/{job['id']}").json())["status"] not in ("done", "failed"):
                time.sleep(0.1)
            totals.append(time.perf_counter() - t)
            statuses.append(j["status"])
            if j["status"] == "failed":
                messages.add(j["message"])
        return {
            "jobs": n_jobs,
            "done": statuses.count("done"),
            "failed": statuses.count("failed"),
            "failure_messages": sorted(messages),
            "upload_ms_median": round(1000 * statistics.median(uploads), 1),
            "seconds_to_done_median": round(statistics.median(totals), 2),
            "payload_kb": round(payload_bytes / 1024, 1),
            "payloads_left_in_redis": len(conn.keys("cyberai:upload:*")),
        }
    finally:
        for p in reversed(procs):
            p.terminate()
            try:
                p.wait(timeout=20)
            except subprocess.TimeoutExpired:
                p.kill()


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--jobs", type=int, default=8)
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    scan = _scan_pdf("\n".join(_heldout_docs(6)[5]["text"].splitlines()[:90]))  # two OCR pages, as in perf_eval
    report = {"machine": _machine(), "scan_kb": round(len(scan) / 1024, 1), "arms": {}}
    for name, payload, own in (
        ("volume, shared disk", "volume", False),
        ("volume, own disk", "volume", True),
        ("redis, own disk", "redis", True),
    ):
        report["arms"][name] = arm(payload, own, scan, args.jobs)
        print(name, report["arms"][name], flush=True)
    if args.out:
        args.out.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
