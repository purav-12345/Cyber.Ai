"""Feature 31: do two API instances on one database see the same documents?

Two uvicorn processes ("A" and "B"), each with its own DATA_DIR (as on two
machines), share one Postgres database. Documents are uploaded to A and B is
searched right away; then they are deleted through A and B is searched again.
``--api-dir`` points at the API to test, so the same script measures the code
before feature 31 (another checkout) and after.

Reported per run: share of uploads B finds; share of deleted documents still
returned by C, a third instance started after the uploads (so it has them loaded
whatever the code); the share of queries where B returns exactly A's top 5; B's
median search latency (which includes the index-version check) and memory.

    python -m cyberai_eval.shared_index_eval --api-dir ../api --db postgresql+psycopg://postgres@127.0.0.1:5433/stale_after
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

from cyberai_eval.perf_eval import _free_port, _heldout_docs, _queries

KEY = "Zm9yLXRlc3RzLW9ubHktMzItYnl0ZXMta2V5LTAwMDA="  # a throwaway key, for this benchmark only


def _start(api_dir: Path, env: dict) -> tuple[subprocess.Popen, object]:
    import httpx

    port = _free_port()
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port), "--log-level", "warning"],
        cwd=api_dir,
        env={**env, "DATA_DIR": tempfile.mkdtemp(prefix="instance-"), "PYTHONPATH": str(api_dir)},
    )
    http = httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=600, trust_env=False)
    for _ in range(900):
        try:
            if http.get("/health").status_code == 200:
                return proc, http
        except httpx.HTTPError:
            pass
        time.sleep(0.2)
    raise RuntimeError("API did not start")


def _rss_mb(pid: int) -> float:
    for line in Path(f"/proc/{pid}/status").read_text().splitlines():
        if line.startswith("VmRSS:"):
            return round(int(line.split()[1]) / 1024)
    return float("nan")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--api-dir", type=Path, required=True)
    p.add_argument("--db", required=True)
    p.add_argument("--vector-store", default="memory")
    p.add_argument("--docs", type=int, default=6)
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    env = {
        **os.environ,
        "AUTH_DISABLED": "1",
        "RATE_LIMIT_PER_MINUTE": "1000000",
        "DATABASE_URL": a.db,
        "DATA_ENCRYPTION_KEY": KEY,
        "VECTOR_STORE": a.vector_store,
        "NO_PROXY": "127.0.0.1,localhost",
    }
    env.pop("REDIS_URL", None)
    docs = _heldout_docs(a.docs)
    (pa, ha), (pb, hb) = _start(a.api_dir.resolve(), env), _start(a.api_dir.resolve(), env)
    try:
        hb.post("/search", json={"query": "warm up"})  # B has built its (empty) index before any upload
        seen, ids = [], []
        for i, d in enumerate(docs):
            code = f"QX{i}ZK{i * 7}"
            text = f"Reference {code}.\n\n" + d["text"]
            r = ha.post("/upload", files={"file": (f"{d['doc_id']}.md", text.encode(), "text/markdown")})
            r.raise_for_status()
            ids.append(r.json()["document_id"])
            hits = hb.post("/search", json={"query": code, "mode": "bm25", "k": 3}).json()["results"]
            seen.append(any(code in h["text"] for h in hits))
        queries = _queries(docs, 60, part=0)
        lat, same = [], []
        for q in queries:
            t = time.perf_counter()
            hits_b = hb.post("/search", json={"query": q, "k": 5}).json()["results"]
            lat.append(1000 * (time.perf_counter() - t))
            hits_a = ha.post("/search", json={"query": q, "k": 5}).json()["results"]
            # Same passages in the same order (texts repeat across chunks, so compare citations too).
            same.append([(h["citation"], h["text"]) for h in hits_a] == [(h["citation"], h["text"]) for h in hits_b])
        rss_b = _rss_mb(pb.pid)
        pc, hc = _start(a.api_dir.resolve(), env)
        try:
            for i in range(len(ids)):
                code = f"QX{i}ZK{i * 7}"
                assert any(
                    code in h["text"]
                    for h in hc.post("/search", json={"query": code, "mode": "bm25"}).json()["results"]
                )
            stale = []
            for i, doc_id in enumerate(ids):
                ha.delete(f"/documents/{doc_id}").raise_for_status()
                code = f"QX{i}ZK{i * 7}"
                hits = hc.post("/search", json={"query": code, "mode": "bm25", "k": 3}).json()["results"]
                stale.append(any(code in h["text"] for h in hits))
        finally:
            pc.terminate()
            pc.wait(timeout=30)
        report = {
            "api_dir": str(a.api_dir),
            "vector_store": a.vector_store,
            "documents": len(docs),
            "uploads_seen_by_b": sum(seen) / len(seen),
            "deleted_still_returned_by_c": sum(stale) / len(stale),
            "b_search_ms_median": round(statistics.median(lat), 1),
            "identical_top5_a_vs_b": round(statistics.mean(same), 4),
            "b_rss_mb": rss_b,
        }
    finally:
        for proc in (pa, pb):
            proc.terminate()
            proc.wait(timeout=30)
    print(json.dumps(report, indent=2))
    if a.out:
        a.out.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
