"""Download every model the configured features use into MODEL_CACHE_DIR (feature 32).

Run at image build time (``docker build --target app-models api``) so a container answers its
first request without downloading anything, and can run with ``HF_HUB_OFFLINE=1`` (no runtime access to
Hugging Face). The grader GGUF is pinned to a revision (GRADER_MODEL_REVISION), so the image holds the evaluated file.

    python -m app.fetch_models            # what the current settings use
    python -m app.fetch_models --list     # show what would be fetched
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

from app.config import get_settings


def _size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file() and not f.is_symlink())


def plan() -> list[tuple[str, callable]]:
    """(name, loader) for each model the settings enable; each loader downloads and loads the model."""
    s = get_settings()
    steps: list[tuple[str, callable]] = []
    if s.enable_dense:
        from app.services.retrieval import models

        steps.append((f"embeddings {s.embedding_model}", models.embedder))
        if s.enable_rerank:
            steps.append((f"reranker {s.reranker_model}", models.reranker))
    if s.enable_injection_guard and s.enable_injection_classifier:
        from app.services import injection

        steps.append((f"injection classifier {injection.CLASSIFIER}", injection.classifier))
    if s.enable_nli:
        from app.services import contradictions

        steps.append((f"NLI {s.nli_model}", contradictions.nli))
    if s.enable_llm_grader and not s.grader_model_path:
        from app.services.grading import local_llm

        steps.append(
            (
                f"grader {s.grader_model_repo}/{s.grader_model_file}",
                lambda: local_llm.model_file(s.grader_model_repo, s.grader_model_file),
            )
        )
        if s.shadow_grader_model_file and not s.shadow_grader_model_path:
            steps.append(
                (
                    f"shadow grader {s.shadow_grader_model_file}",
                    lambda: local_llm.model_file(s.grader_model_repo, s.shadow_grader_model_file),
                )
            )
    return steps


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--list", action="store_true", help="list the models without downloading")
    a = p.parse_args()
    cache = get_settings().model_cache_dir
    steps = plan()
    for name, load in steps:
        if a.list:
            print(name)
            continue
        started = time.perf_counter()
        load()
        print(f"{name}: ready in {time.perf_counter() - started:.1f} s", flush=True)
    if not a.list:
        cache.mkdir(parents=True, exist_ok=True)
        print(f"{len(steps)} models in {cache} ({_size(cache) / 1e9:.2f} GB)")


if __name__ == "__main__":
    main()
