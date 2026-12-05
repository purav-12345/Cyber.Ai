"""Runtime configuration, read from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path


def _bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _list(value: str | None, default: list[str]) -> list[str]:
    if not value:
        return default
    return [item.strip() for item in value.split(",") if item.strip()]


@dataclass(frozen=True)
class Settings:
    # Where uploaded files and generated artefacts are written.
    data_dir: Path = field(default_factory=lambda: Path(os.getenv("DATA_DIR", "./data")).resolve())
    # Optional SQL database (Postgres in docker-compose, unset for local dev).
    database_url: str | None = field(default_factory=lambda: os.getenv("DATABASE_URL") or None)
    # Optional Redis (job queue / cache).
    redis_url: str | None = field(default_factory=lambda: os.getenv("REDIS_URL") or None)
    # Origins allowed by CORS.
    cors_origins: list[str] = field(default_factory=lambda: _list(os.getenv("CORS_ORIGINS"), ["*"]))
    # Load SecureBERT for masked-term prediction (needs torch + transformers).
    enable_securebert: bool = field(default_factory=lambda: _bool(os.getenv("ENABLE_SECUREBERT")))
    # Load llmware models for RAG / summarisation (needs requirements-ml.txt).
    enable_llm: bool = field(default_factory=lambda: _bool(os.getenv("ENABLE_LLM"), True))


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    return settings
