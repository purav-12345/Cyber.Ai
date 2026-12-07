"""Feature 33: does a second API instance reuse the first one's model work?

Each "instance" is a fresh Python process that runs the CI retrieval benchmark
(index every document of the CI split, then answer every control's question with
hybrid search plus reranking), exactly as the eval harness does. With the
in-process cache (``CACHE_BACKEND=memory``) a second instance starts cold and
repeats every embedding and reranker call; with ``CACHE_BACKEND=redis`` it reads
what the first instance stored.

Four runs, in order: memory A, memory B, then redis A (Redis flushed first) and
redis B. Per run: wall time, model calls (cache misses), shared-cache hits and
the retrieval metrics, which must be identical across runs.

    python -m cyberai_eval.shared_cache_eval --redis-url redis://127.0.0.1:6390/0 --out reports/shared-cache.json
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

from cyberai_eval.systems import API_DIR  # noqa: F401  (puts the API on sys.path)


def instance(split: str) -> dict:
    from app.services.retrieval import models

    from cyberai_eval import synth, tasks
    from cyberai_eval.paths import SYNTH_DIR
    from cyberai_eval.run import SPLITS
    from cyberai_eval.systems import HybridRerankSystem

    first, last, per_doc = SPLITS[split]
    docs = synth.load_corpus(SYNTH_DIR)[first:last]
    models.embedder()  # model loading is not what is being compared
    models.reranker()
    started = time.perf_counter()
    result = tasks.retrieval(HybridRerankSystem(), docs, controls_per_doc=per_doc)
    seconds = time.perf_counter() - started
    stats = models.cache_stats()
    return {
        "seconds": round(seconds, 2),
        "retrieval": {k: round(v, 4) for k, v in result.items() if k != "ms_per_query"},
        "embedded_passages": stats["passage"]["misses"] - stats["passage"].get("shared", {}).get("hits", 0),
        "reranked_pairs": stats["rerank"]["misses"] - stats["rerank"].get("shared", {}).get("hits", 0),
        "caches": stats,
    }


def _run(backend: str, redis_url: str, split: str) -> dict:
    env = dict(os.environ, CACHE_BACKEND=backend, REDIS_URL=redis_url)
    out = subprocess.run(
        [sys.executable, "-m", "cyberai_eval.shared_cache_eval", "--instance", "--split", split],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(out.stdout.strip().splitlines()[-1])


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--redis-url", default="redis://127.0.0.1:6390/0")
    p.add_argument("--split", default="ci")
    p.add_argument("--instance", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    if args.instance:
        print(json.dumps(instance(args.split)))
        return

    import redis

    conn = redis.Redis.from_url(args.redis_url)
    runs = {}
    for backend in ("memory", "redis"):
        conn.flushdb()
        for name in ("A", "B"):
            runs[f"{backend} {name}"] = r = _run(backend, args.redis_url, args.split)
            print(
                f"{backend:6} {name}: {r['seconds']:7.2f}s  embedded {r['embedded_passages']:6}  "
                f"reranked {r['reranked_pairs']:6}  recall@5 {r['retrieval']['recall_at_5']}",
                flush=True,
            )
    info = conn.info("memory")
    report = {
        "split": args.split,
        "machine": {"cpus": os.cpu_count(), "processor": platform.processor() or platform.machine()},
        "runs": runs,
        "redis": {"keys": conn.dbsize(), "used_memory_mb": round(info["used_memory"] / 2**20, 1)},
        "identical_results": len({json.dumps(r["retrieval"], sort_keys=True) for r in runs.values()}) == 1,
    }
    if args.out:
        args.out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "runs"}))


if __name__ == "__main__":
    main()
