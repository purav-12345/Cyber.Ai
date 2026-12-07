"""Start the API with ``WEB_CONCURRENCY`` processes (feature 35).

    WEB_CONCURRENCY=4 python -m app.serve

Each process serves requests on its own CPU share: the models run in native code
but the request handling around them holds Python's GIL, so a single process stops
scaling well before the CPUs are busy. Before the processes start, this sets up
what makes several of them behave as one API:

* ``PROMETHEUS_MULTIPROC_DIR``: every process writes its metrics to files there
  (emptied at start), and ``/metrics`` adds them up, whichever process answers.
* ``MODEL_THREADS`` (see app.config): the embedding and reranker models get the
  CPUs divided between the processes instead of each taking all of them.

What processes share otherwise lives outside them: the database (the search index
is reloaded when another process changes it, feature 31), Redis (rate limits,
the model caches of feature 33, the parse queue of feature 34). For containers on
several machines, put any load balancer in front of them.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path


def main() -> None:
    import uvicorn

    workers = max(1, int(os.getenv("WEB_CONCURRENCY", "1")))
    if workers > 1:
        folder = Path(os.getenv("PROMETHEUS_MULTIPROC_DIR") or Path(tempfile.gettempdir()) / "cyberai-metrics")
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        for old in folder.glob("*.db"):  # counters of processes from an earlier start
            old.unlink()
        os.environ["PROMETHEUS_MULTIPROC_DIR"] = str(folder)
    uvicorn.run(
        "app.main:app",
        host=os.getenv("HOST", "0.0.0.0"),  # nosec B104 - inside a container, published by the runtime
        port=int(os.getenv("PORT", "8000")),
        workers=workers,
        log_level=os.getenv("LOG_LEVEL", "info"),
    )


if __name__ == "__main__":
    main()
