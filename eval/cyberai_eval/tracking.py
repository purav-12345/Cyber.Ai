"""Feature 36: experiment tracking and a model registry (MLflow), both optional.

Every evaluation (``python -m cyberai_eval.run ... --track``) and fine-tuning step
becomes an MLflow run: its parameters (systems, split, git commit, dataset hashes,
grader model file and revision), every numeric metric of the report, and the
report itself. Tracking is off unless ``--track`` is given or
``MLFLOW_TRACKING_URI`` is set; without MLflow installed it is a no-op with a
warning, so CI and local runs need nothing new.

The registry holds the grader models: a version records where the GGUF file is
(Hugging Face repository, file and pinned revision, or a local path) and the run
that evaluated it, and the aliases ``champion`` (served) and ``challenger``
(shadow-graded, feature 30) say which is which. Deployment reads the registry
instead of hand-copied settings:

    python -m cyberai_eval.registry env cyberai-grader   # GRADER_* for the champion, SHADOW_* for the challenger

    pip install -r requirements-tracking.txt
    export MLFLOW_TRACKING_URI=sqlite:///mlruns.db
"""

from __future__ import annotations

import hashlib
import logging
import os
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

logger = logging.getLogger(__name__)

EXPERIMENT = "cyberai-eval"
DEFAULT_URI = "sqlite:///mlruns.db"


def enabled(flag: bool = False) -> bool:
    return flag or bool(os.getenv("MLFLOW_TRACKING_URI"))


def _mlflow():
    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    try:
        import mlflow
    except ImportError:
        logger.warning("MLflow is not installed (pip install -r requirements-tracking.txt); not tracking")
        return None
    mlflow.set_tracking_uri(os.getenv("MLFLOW_TRACKING_URI", DEFAULT_URI))
    return mlflow


def git_sha() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def file_hash(path: Path) -> str:
    """Short content hash of a file or of every file under a folder (dataset lineage)."""
    h = hashlib.sha256()
    files = sorted(p for p in path.rglob("*") if p.is_file()) if path.is_dir() else [path]
    for f in files:
        h.update(str(f.relative_to(path) if path.is_dir() else f.name).encode())
        h.update(f.read_bytes())
    return h.hexdigest()[:16]


def flatten(report: dict, prefix: str = "") -> dict[str, float]:
    """Every numeric leaf of a report as an MLflow metric name (``system.task.metric``)."""
    out: dict[str, float] = {}
    for k, v in report.items():
        name = f"{prefix}.{k}" if prefix else str(k)
        if isinstance(v, bool):
            continue
        if isinstance(v, int | float):
            out[_clean(name)] = float(v)
        elif isinstance(v, dict):
            out.update(flatten(v, name))
    return out


def _clean(name: str) -> str:
    # MLflow allows letters, digits and _-. /: everything else (e.g. "<" in bucket names) becomes "_".
    return "".join(c if c.isalnum() or c in "_-. /" else "_" for c in name)[:250]


def grader_params() -> dict[str, str]:
    from app.config import get_settings

    s = get_settings()
    return {
        "grader_model": s.grader_model_path or f"{s.grader_model_repo}/{s.grader_model_file}",
        "grader_revision": s.grader_model_revision,
        "grader_prompt": s.grader_prompt,
        "embedding_model": s.embedding_model,
        "reranker_model": s.reranker_model,
    }


@contextmanager
def run(name: str, params: dict, tags: dict | None = None, flag: bool = False) -> Iterator[object | None]:
    """An MLflow run (or ``None`` when tracking is off): log metrics and artifacts on what it yields."""
    mlflow = _mlflow() if enabled(flag) else None
    if mlflow is None:
        yield None
        return
    mlflow.set_experiment(EXPERIMENT)
    with mlflow.start_run(run_name=name, tags={"git_sha": git_sha(), **(tags or {})}) as active:
        mlflow.log_params({k: str(v)[:500] for k, v in params.items()})
        yield active
        logger.info("Tracked as MLflow run %s", active.info.run_id)


def log_report(report: dict, artifacts: list[Path]) -> None:
    import mlflow

    metrics = flatten(report.get("systems") or report.get("results") or report)
    for i in range(0, len(metrics), 500):  # MLflow takes at most 1000 metrics per batch
        mlflow.log_metrics(dict(list(metrics.items())[i : i + 500]))
    for path in artifacts:
        if path.exists():
            mlflow.log_artifact(str(path))
