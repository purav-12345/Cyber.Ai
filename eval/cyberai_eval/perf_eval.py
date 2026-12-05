"""Feature 23: speed, memory and cost on a CPU-only machine.

Three measurements, each on held-out data:

* ``quant``: the local grading model (Qwen2.5-1.5B-Instruct, GGUF) at several
  quantisation levels. For each file, in a fresh process: load time, resident
  memory, generation speed (tokens per second) and grading accuracy and latency
  on the hand-written held-out answers.
* ``assessment``: one organisation's assessment through the API, step by step
  (upload and index documents, coverage heat map, drafted answers, a repeat
  view, then one more document and a re-assessment), with the embedding and
  reranker and grade caches on and off. Reports wall time and CPU seconds per step.
* ``load``: the API under concurrent searches, served by uvicorn in its own
  process. Then the same searches while scanned PDFs are OCR'd in the
  background, once with parsing in the API process (``JOB_QUEUE=thread``) and
  once in a separate RQ worker (``JOB_QUEUE=rq``).

    python -m cyberai_eval.perf_eval quant assessment load --out reports/performance.json

Timings depend on the machine; the report records its CPU count and model.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import resource
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

from cyberai_eval.systems import API_DIR  # noqa: F401  (puts the API on sys.path)

EVAL_DIR = Path(__file__).resolve().parents[1]
QUANTS = (
    "qwen2.5-1.5b-instruct-q4_k_m.gguf",
    "qwen2.5-1.5b-instruct-q5_k_m.gguf",
    "qwen2.5-1.5b-instruct-q8_0.gguf",
    "qwen2.5-1.5b-instruct-fp16.gguf",
)
GEN_PROMPT = "Explain in one paragraph why multi-factor authentication reduces the risk of account takeover."


def _p(xs: list[float], q: float) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(q * (len(xs) - 1))))]


def _rss_mb() -> float:
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1]) / 1024
    return float("nan")


def _machine() -> dict:
    cpu = ""
    try:
        cpu = next(
            line.split(":", 1)[1].strip()
            for line in Path("/proc/cpuinfo").read_text().splitlines()
            if line.startswith("model name")
        )
    except (OSError, StopIteration):
        pass
    return {"cpus": os.cpu_count(), "cpu": cpu, "python": platform.python_version()}


# ------------------------------------------------------------------ quantisation


def quant_one(filename: str, limit: int | None) -> dict:
    """Run in a fresh process: one GGUF file's memory, speed and grading accuracy."""
    from cyberai_eval.answers import load_answers
    from cyberai_eval.paths import HELDOUT_ANSWERS_PATH

    os.environ["GRADER_MODEL_FILE"] = filename
    from app.config import get_settings
    from app.services.grading import local_llm

    get_settings.cache_clear()
    before = _rss_mb()
    started = time.perf_counter()
    llm = local_llm.load_model()
    load_s = time.perf_counter() - started
    rss = _rss_mb() - before

    speeds = []
    for _ in range(3):
        t = time.perf_counter()
        out = llm.create_completion(GEN_PROMPT, max_tokens=128, temperature=0.0)
        speeds.append(out["usage"]["completion_tokens"] / (time.perf_counter() - t))

    rows = [r for r in load_answers(HELDOUT_ANSWERS_PATH) if r.get("category") == "handwritten"][:limit]
    correct, latency, invalid = 0, [], 0
    for r in rows:
        t = time.perf_counter()
        try:
            label = local_llm.grade(r["question"], r["answer"]).label
        except local_llm.InvalidOutput:
            label, invalid = None, invalid + 1
        latency.append(time.perf_counter() - t)
        correct += label == r["label"]
    return {
        "file": filename,
        "size_mb": round(Path(llm.model_path).stat().st_size / 2**20),
        "load_seconds": round(load_s, 2),
        "rss_mb": round(rss),
        "tokens_per_second": round(statistics.median(speeds), 1),
        "answers": len(rows),
        "accuracy": correct / len(rows) if rows else None,
        "invalid_outputs": invalid,
        "grade_seconds_median": round(statistics.median(latency), 2),
        "grade_seconds_p95": round(_p(latency, 0.95), 2),
    }


def quant(limit: int | None, files: tuple[str, ...] = QUANTS) -> list[dict]:
    out = []
    for f in files:
        cmd = [sys.executable, "-m", "cyberai_eval.perf_eval", "_quant_one", f]
        if limit:
            cmd += ["--limit", str(limit)]
        res = subprocess.run(cmd, cwd=EVAL_DIR, capture_output=True, text=True)
        if res.returncode != 0:
            out.append({"file": f, "error": res.stderr.strip().splitlines()[-1] if res.stderr.strip() else "failed"})
        else:
            out.append(json.loads(res.stdout.strip().splitlines()[-1]))
        print(out[-1], flush=True)
    return out


# ------------------------------------------------------------------ assessment


def _heldout_docs(n: int) -> list[dict]:
    from cyberai_eval import synth
    from cyberai_eval.run import SPLITS, SYNTH_DIR

    first, _, _ = SPLITS["holdout"]
    return synth.load_corpus(SYNTH_DIR)[first : first + n]


def assessment_once(caches: bool, docs: list[dict]) -> dict:
    """One organisation's assessment through the API, timed step by step."""
    from app.config import get_settings
    from app.services.retrieval import models
    from fastapi.testclient import TestClient

    os.environ.update(
        {
            "AUTH_DISABLED": "1",
            "RATE_LIMIT_PER_MINUTE": "100000",
            "DATA_DIR": tempfile.mkdtemp(prefix="perf-"),
            "EMBED_CACHE_SIZE": "50000" if caches else "0",
            "RERANK_CACHE_SIZE": "50000" if caches else "0",
            "GRADE_CACHE_SIZE": "20000" if caches else "0",
        }
    )
    get_settings.cache_clear()
    models._caches.cache_clear()
    from app.main import app

    client = TestClient(app)
    steps = []

    def step(name: str, fn) -> None:
        w, c = time.perf_counter(), time.process_time()
        r = fn()
        assert r.status_code < 300, (name, r.status_code, r.text[:200])
        steps.append(
            {
                "step": name,
                "seconds": round(time.perf_counter() - w, 2),
                "cpu_seconds": round(time.process_time() - c, 2),
            }
        )
        print(caches, steps[-1], flush=True)

    def upload(d: dict):
        return lambda: client.post(
            "/upload", files={"file": (f"{d['doc_id']}.md", d["text"].encode(), "text/markdown")}
        )

    for i, d in enumerate(docs[:-1]):
        step(f"upload document {i + 1}", upload(d))
    step("coverage heat map", lambda: client.get("/coverage"))
    step("draft answers (prefill)", lambda: client.post("/prefill"))
    step("coverage heat map again", lambda: client.get("/coverage"))
    step("upload one more document", upload(docs[-1]))
    step("coverage after the new document", lambda: client.get("/coverage"))
    step("draft answers again", lambda: client.post("/prefill"))
    return {
        "caches": caches,
        "steps": steps,
        "total_seconds": round(sum(s["seconds"] for s in steps), 1),
        "total_cpu_seconds": round(sum(s["cpu_seconds"] for s in steps), 1),
        "cache_stats": models.cache_stats(),
    }


def assessment(n_docs: int) -> dict:
    docs = _heldout_docs(n_docs)
    out = {}
    for caches in (False, True):  # each in a fresh process so model warm-up is counted equally
        cmd = [sys.executable, "-m", "cyberai_eval.perf_eval", "_assessment_one", "--n-docs", str(n_docs)]
        cmd += ["--caches"] if caches else []
        res = subprocess.run(cmd, cwd=EVAL_DIR, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(res.stderr[-2000:])
        out["on" if caches else "off"] = json.loads(res.stdout.strip().splitlines()[-1])
    out["documents"] = [d["doc_id"] for d in docs]
    out["words"] = sum(len(d["text"].split()) for d in docs)
    return out


# ------------------------------------------------------------------ load


def _free_port() -> int:
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _Server:
    """uvicorn (and, for JOB_QUEUE=rq, redis-server and an RQ worker) in their own processes."""

    def __init__(self, queue: str) -> None:
        self.port = _free_port()
        self.data = tempfile.mkdtemp(prefix="perf-load-")
        self.env = {
            **os.environ,
            "AUTH_DISABLED": "1",
            "RATE_LIMIT_PER_MINUTE": "1000000",
            "DATA_DIR": self.data,
            "JOB_QUEUE": queue,
            # Caches off: every arm reuses sentences from the same documents, and cached answers from an
            # earlier arm would make later arms look faster.
            "EMBED_CACHE_SIZE": "0",
            "RERANK_CACHE_SIZE": "0",
            "GRADE_CACHE_SIZE": "0",
            "PYTHONPATH": str(API_DIR),
            "NO_PROXY": "127.0.0.1,localhost",
        }
        self.procs: list[subprocess.Popen] = []
        if queue == "rq":
            rport = _free_port()
            self.procs.append(
                subprocess.Popen(
                    ["redis-server", "--port", str(rport), "--save", "", "--appendonly", "no"],
                    stdout=subprocess.DEVNULL,
                )
            )
            self.env["REDIS_URL"] = f"redis://127.0.0.1:{rport}/0"
            time.sleep(0.5)
            rq = str(Path(sys.executable).with_name("rq"))
            self.procs.append(
                subprocess.Popen(
                    [rq, "worker", "parsing", "--url", self.env["REDIS_URL"]],
                    cwd=API_DIR,
                    env=self.env,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            )
        else:
            self.env.pop("REDIS_URL", None)
        self.procs.append(
            subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(self.port), "--log-level", "warning"],
                cwd=API_DIR,
                env=self.env,
            )
        )
        import httpx

        self.http = httpx.Client(base_url=f"http://127.0.0.1:{self.port}", timeout=600, trust_env=False)
        for _ in range(600):
            try:
                if self.http.get("/health").status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.2)

    def close(self) -> None:
        for p in reversed(self.procs):
            p.terminate()
            try:
                p.wait(timeout=20)
            except subprocess.TimeoutExpired:
                p.kill()


def _searches(server: _Server, queries: list[str], concurrency: int) -> dict:
    from concurrent.futures import ThreadPoolExecutor

    import httpx

    latencies: list[float] = []
    errors = 0
    lock = threading.Lock()

    def one(q: str) -> None:
        nonlocal errors
        with httpx.Client(base_url=server.http.base_url, timeout=600, trust_env=False) as c:
            t = time.perf_counter()
            r = c.post("/search", json={"query": q})
            dt = time.perf_counter() - t
        with lock:
            if r.status_code == 200:
                latencies.append(dt)
            else:
                errors += 1

    started = time.perf_counter()
    with ThreadPoolExecutor(concurrency) as pool:
        list(pool.map(one, queries))
    elapsed = time.perf_counter() - started
    return {
        "concurrency": concurrency,
        "requests": len(queries),
        "errors": errors,
        "per_second": round(len(latencies) / elapsed, 2),
        "ms_median": round(1000 * statistics.median(latencies)) if latencies else None,
        "ms_p95": round(1000 * _p(latencies, 0.95)) if latencies else None,
    }


def _queries(docs: list[dict], n: int, part: int) -> list[str]:
    """The ``part``-th block of ``n`` sentences from a fixed shuffle (blocks overlap when the pool is short;
    the load server runs with caches off, so repeats cost the same)."""
    import random

    from app.services.coverage import sentences

    pool = [s for d in docs for s in sentences(d["text"]) if 6 <= len(s.split()) <= 25]
    random.Random(0).shuffle(pool)
    start = (part * n) % max(1, len(pool) - n + 1)
    return pool[start : start + n]


def _scan_pdf(text: str) -> bytes:
    from cyberai_eval.chat_parse_eval import render

    return render(text, "scanned .pdf")[0]


def load(n_requests: int, levels: tuple[int, ...]) -> dict:
    docs = _heldout_docs(4)
    out: dict = {"levels": [], "during_parsing": {}}
    scan = _scan_pdf("\n".join(_heldout_docs(6)[5]["text"].splitlines()[:90]))  # two OCR pages
    for queue in ("thread", "rq"):
        server = _Server(queue)
        try:
            for d in docs:
                r = server.http.post(
                    "/upload", files={"file": (f"{d['doc_id']}.md", d["text"].encode(), "text/markdown")}
                )
                assert r.status_code == 200, r.text
            server.http.post("/search", json={"query": "warm up the models"})
            if queue == "thread":  # plain search throughput does not depend on the parse queue
                for i, c in enumerate(levels):
                    out["levels"].append(_searches(server, _queries(docs, n_requests, part=i), c))
                    print(queue, out["levels"][-1], flush=True)
            quiet = _searches(server, _queries(docs, n_requests, part=len(levels)), 4)
            stop = threading.Event()
            parsed = [0]

            def parse_loop(server=server, stop=stop, parsed=parsed) -> None:
                while not stop.is_set():
                    job = server.http.post(
                        "/upload", params={"background": True}, files={"file": ("scan.pdf", scan, "application/pdf")}
                    ).json()["job"]
                    while server.http.get(f"/jobs/{job['id']}").json()["status"] not in ("done", "failed"):
                        time.sleep(0.2)
                    parsed[0] += 1

            t = threading.Thread(target=parse_loop)
            t.start()
            time.sleep(3)
            busy = _searches(server, _queries(docs, n_requests, part=len(levels) + 1), 4)
            stop.set()
            t.join()
            out["during_parsing"][queue] = {"quiet": quiet, "while_parsing": busy, "scans_parsed": parsed[0]}
            print(queue, out["during_parsing"][queue], flush=True)
        finally:
            server.close()
    return out


# ------------------------------------------------------------------ report


def to_markdown(r: dict) -> str:
    m = r["machine"]
    lines = ["# Performance on CPU", "", f"{m['cpus']} CPUs ({m['cpu']}), Python {m['python']}.", ""]
    if "quant" in r:
        lines += [
            "## Grading model quantisation (Qwen2.5-1.5B-Instruct)",
            "",
            "| File | Size | Resident memory | Load | Tokens/s | Grading accuracy | Grade median | Grade p95 |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for q in r["quant"]:
            if "error" in q:
                lines.append(f"| {q['file']} | error: {q['error']} |||||||")
                continue
            lines.append(
                f"| {q['file']} | {q['size_mb']:,} MB | {q['rss_mb']:,} MB | {q['load_seconds']} s | "
                f"{q['tokens_per_second']} | {q['accuracy']:.1%} ({q['answers']}) | {q['grade_seconds_median']} s | "
                f"{q['grade_seconds_p95']} s |"
            )
        lines.append("")
    if "assessment" in r:
        a = r["assessment"]
        lines += [
            f"## One assessment ({len(a['documents'])} held-out documents, {a['words']:,} words)",
            "",
            "| Step | Caches off: wall | CPU | Caches on: wall | CPU |",
            "|---|---|---|---|---|",
        ]
        for off, on in zip(a["off"]["steps"], a["on"]["steps"], strict=True):
            lines.append(
                f"| {off['step']} | {off['seconds']} s | {off['cpu_seconds']} s | {on['seconds']} s | {on['cpu_seconds']} s |"
            )
        lines.append(
            f"| **total** | {a['off']['total_seconds']} s | {a['off']['total_cpu_seconds']} s | "
            f"{a['on']['total_seconds']} s | {a['on']['total_cpu_seconds']} s |"
        )
        hits = {k: v["hit_rate"] for k, v in a["on"]["cache_stats"].items()}
        lines += ["", f"Cache hit rates with caches on: {hits}.", ""]
    if "load" in r:
        lo = r["load"]
        lines += [
            "## Concurrent searches",
            "",
            "| Clients | Requests/s | Median | p95 | Errors |",
            "|---|---|---|---|---|",
        ]
        lines += [
            f"| {x['concurrency']} | {x['per_second']} | {x['ms_median']} ms | {x['ms_p95']} ms | {x['errors']} |"
            for x in lo["levels"]
        ]
        lines += [
            "",
            "## Searches while scanned PDFs are parsed (4 clients)",
            "",
            "| Parsing runs in | Quiet: median / p95 | While parsing: median / p95 | Requests/s while parsing | Scans parsed |",
            "|---|---|---|---|---|",
        ]
        for q, x in lo["during_parsing"].items():
            name = "the API process (thread)" if q == "thread" else "a separate RQ worker"
            lines.append(
                f"| {name} | {x['quiet']['ms_median']} / {x['quiet']['ms_p95']} ms | "
                f"{x['while_parsing']['ms_median']} / {x['while_parsing']['ms_p95']} ms | "
                f"{x['while_parsing']['per_second']} | {x['scans_parsed']} |"
            )
    return "\n".join(lines) + "\n"


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("parts", nargs="+", help="quant, assessment, load (or the internal _quant_one FILE)")
    p.add_argument("--limit", type=int, default=None, help="grade at most this many answers per quantisation")
    p.add_argument("--n-docs", type=int, default=4)
    p.add_argument("--requests", type=int, default=80, help="searches per load level")
    p.add_argument("--levels", default="1,4,16")
    p.add_argument("--caches", action="store_true")
    p.add_argument("--quants", default=",".join(QUANTS))
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    if a.parts[0] == "_quant_one":
        print(json.dumps(quant_one(a.parts[1], a.limit)))
        return
    if a.parts[0] == "_assessment_one":
        print(json.dumps(assessment_once(a.caches, _heldout_docs(a.n_docs))))
        return
    report: dict = {"machine": _machine(), "id": uuid.uuid4().hex[:8]}
    if a.out and a.out.exists():  # parts can be measured separately and merged
        report = {**json.loads(a.out.read_text()), "machine": _machine()}
    if "quant" in a.parts:
        report["quant"] = quant(a.limit, tuple(a.quants.split(",")))
    if "assessment" in a.parts:
        report["assessment"] = assessment(a.n_docs)
    if "load" in a.parts:
        report["load"] = load(a.requests, tuple(int(x) for x in a.levels.split(",")))
    report["peak_rss_mb_this_process"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)
    md = to_markdown(report)
    print(md)
    if a.out:
        a.out.write_text(json.dumps(report, indent=2) + "\n")
        a.out.with_suffix(".md").write_text(md)


if __name__ == "__main__":
    main()
