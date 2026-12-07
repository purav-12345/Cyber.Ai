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


def _int(value: str | None, default: int) -> int:
    try:
        return int(value) if value else default
    except ValueError:
        return default


def _env(name: str) -> str | None:
    return os.getenv(name) or None


@dataclass(frozen=True)
class Settings:
    # Where uploaded files and generated artefacts are written.
    data_dir: Path = field(default_factory=lambda: Path(os.getenv("DATA_DIR", "./data")).resolve())
    # SQL database. Defaults to SQLite inside DATA_DIR; Postgres in docker-compose.
    database_url: str | None = field(default_factory=lambda: _env("DATABASE_URL"))
    # Feature 31: where dense vectors are searched: "memory" (each instance loads them) or "pgvector".
    vector_store: str = field(default_factory=lambda: os.getenv("VECTOR_STORE", "memory"))
    # Optional Redis (rate limiting, job queue, cache).
    redis_url: str | None = field(default_factory=lambda: _env("REDIS_URL"))
    # Origins allowed by CORS. Never "*" together with credentials.
    cors_origins: list[str] = field(default_factory=lambda: _list(os.getenv("CORS_ORIGINS"), ["http://localhost:3000"]))
    # Load SecureBERT for masked-term prediction (needs torch + transformers).
    enable_securebert: bool = field(default_factory=lambda: _bool(os.getenv("ENABLE_SECUREBERT")))
    # Load llmware models for RAG / summarisation (needs requirements-ml.txt).
    enable_llm: bool = field(default_factory=lambda: _bool(os.getenv("ENABLE_LLM"), True))
    # Expose /docs and /openapi.json.
    enable_docs: bool = field(default_factory=lambda: _bool(os.getenv("ENABLE_DOCS"), True))

    # --- Authentication (Clerk session JWTs) ---
    # Local development only: accept requests without a token as a fixed dev user.
    auth_disabled: bool = field(default_factory=lambda: _bool(os.getenv("AUTH_DISABLED")))
    # Public demo without sign-in: each browser's X-Demo-Session id gets its own workspace.
    demo_mode: bool = field(default_factory=lambda: _bool(os.getenv("DEMO_MODE")))
    # PEM public key for networkless verification (Clerk "JWT public key").
    clerk_jwt_key: str | None = field(default_factory=lambda: _env("CLERK_JWT_KEY"))
    # JWKS endpoint, e.g. https://<instance>.clerk.accounts.dev/.well-known/jwks.json
    clerk_jwks_url: str | None = field(default_factory=lambda: _env("CLERK_JWKS_URL"))
    # Expected issuer (Frontend API URL). Optional but recommended.
    clerk_issuer: str | None = field(default_factory=lambda: _env("CLERK_ISSUER"))
    # Allowed `azp` values (frontend origins). Empty = do not check.
    clerk_authorized_parties: list[str] = field(
        default_factory=lambda: _list(os.getenv("CLERK_AUTHORIZED_PARTIES"), [])
    )

    # --- Abuse protection ---
    max_upload_mb: int = field(default_factory=lambda: _int(os.getenv("MAX_UPLOAD_MB"), 20))
    rate_limit_per_minute: int = field(default_factory=lambda: _int(os.getenv("RATE_LIMIT_PER_MINUTE"), 60))

    # --- Retrieval ---
    # Local ONNX models (fastembed). Downloaded once into model_cache_dir.
    embedding_model: str = field(default_factory=lambda: os.getenv("EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5"))
    reranker_model: str = field(default_factory=lambda: os.getenv("RERANKER_MODEL", "Xenova/ms-marco-MiniLM-L-6-v2"))
    enable_dense: bool = field(default_factory=lambda: _bool(os.getenv("ENABLE_DENSE"), True))
    enable_rerank: bool = field(default_factory=lambda: _bool(os.getenv("ENABLE_RERANK"), True))
    # "builtin" (pypdf / python-docx) or "docling" (layout-aware, needs requirements-docling.txt)
    parser_backend: str = field(default_factory=lambda: os.getenv("PARSER_BACKEND", "builtin"))
    # Answer grading (feature 5): rules always; a local GGUF model for low-confidence answers.
    enable_llm_grader: bool = field(default_factory=lambda: _bool(os.getenv("ENABLE_LLM_GRADER"), True))
    grader_model_repo: str = field(
        default_factory=lambda: os.getenv("GRADER_MODEL_REPO", "Qwen/Qwen2.5-1.5B-Instruct-GGUF")
    )
    grader_model_file: str = field(
        default_factory=lambda: os.getenv("GRADER_MODEL_FILE", "qwen2.5-1.5b-instruct-q4_k_m.gguf")
    )
    # Feature 24: a local GGUF file (e.g. the fine-tuned grader) instead of the repository download, and
    # the prompt it expects: "fewshot" (general model) or "finetuned" (also returns gap and follow-up).
    grader_model_path: str = field(default_factory=lambda: os.getenv("GRADER_MODEL_PATH", ""))
    # Feature 32: the repository commit the GGUF files are downloaded from (offline-capable, reproducible).
    grader_model_revision: str = field(
        default_factory=lambda: os.getenv("GRADER_MODEL_REVISION", "91cad51170dc346986eccefdc2dd33a9da36ead9")
    )
    grader_prompt: str = field(default_factory=lambda: os.getenv("GRADER_PROMPT", "fewshot"))
    # Feature 30: shadow grading. A challenger model (a file in GRADER_MODEL_REPO, or a local path) grades
    # the same answers in the background; its grades are stored and compared, never shown or scored.
    shadow_grader_model_file: str = field(default_factory=lambda: os.getenv("SHADOW_GRADER_MODEL_FILE", ""))
    shadow_grader_model_path: str = field(default_factory=lambda: os.getenv("SHADOW_GRADER_MODEL_PATH", ""))
    shadow_grader_prompt: str = field(default_factory=lambda: os.getenv("SHADOW_GRADER_PROMPT", "fewshot"))
    shadow_sample_rate: float = field(default_factory=lambda: float(os.getenv("SHADOW_SAMPLE_RATE", "1.0")))
    # One thread by default, so the challenger takes at most one core from production grading.
    shadow_threads: int = field(default_factory=lambda: int(os.getenv("SHADOW_THREADS", "1")))
    shadow_queue_size: int = field(default_factory=lambda: int(os.getenv("SHADOW_QUEUE_SIZE", "100")))

    @property
    def shadow_enabled(self) -> bool:
        return bool(self.shadow_grader_model_file or self.shadow_grader_model_path)

    # Prefill gates: on the eval CI split, the most auto-answers with false evidence <= 1%
    # (eval/reports/prefill.md). Relevance is
    # the reranker probability, or dense cosine, or question-term coverage (BM25 only).
    prefill_min_relevance: float = field(default_factory=lambda: float(os.getenv("PREFILL_MIN_RELEVANCE", "0.95")))
    prefill_min_dense: float = field(default_factory=lambda: float(os.getenv("PREFILL_MIN_DENSE", "0.8")))
    prefill_min_keyword: float = field(default_factory=lambda: float(os.getenv("PREFILL_MIN_KEYWORD", "0.6")))
    # Policy-practice contradictions (feature 10): local NLI model and the decision rule.
    # "either" at 0.95 was tuned with hybrid + reranker retrieval, the default when dense
    # models are on (eval/reports/contradictions.md); with BM25 only, tuning picked 0.30.
    enable_nli: bool = field(default_factory=lambda: _bool(os.getenv("ENABLE_NLI"), True))
    nli_model: str = field(default_factory=lambda: os.getenv("NLI_MODEL", "cross-encoder/nli-deberta-v3-small"))
    # Downloads are pinned to a commit (see contradictions.NLI_REVISIONS); set this for another NLI_MODEL.
    nli_model_revision: str = field(default_factory=lambda: os.getenv("NLI_MODEL_REVISION", ""))
    contradiction_method: str = field(default_factory=lambda: os.getenv("CONTRADICTION_METHOD", "either"))
    contradiction_threshold: float = field(default_factory=lambda: float(os.getenv("CONTRADICTION_THRESHOLD", "0.95")))
    prefill_min_confidence: float = field(default_factory=lambda: float(os.getenv("PREFILL_MIN_CONFIDENCE", "0.5")))
    # Adaptive questioning (feature 4): stop once every domain's score std is at most this.
    # 0.18 = fewest questions with domain-gap kappa >= 0.8 on the eval tuning split.
    adaptive_max_std: float = field(default_factory=lambda: float(os.getenv("ADAPTIVE_MAX_STD", "0.18")))
    # History and benchmarks (feature 16): peer averages need at least this many other
    # organisations. Score changes below these are within measurement noise: the 95th
    # percentile difference between two assessments of an unchanged organisation
    # (eval/reports/history.md), for the overall score and for one domain.
    benchmark_min_peers: int = field(default_factory=lambda: int(os.getenv("BENCHMARK_MIN_PEERS", "5")))
    trend_min_change: float = field(default_factory=lambda: float(os.getenv("TREND_MIN_CHANGE", "14")))
    trend_min_change_domain: float = field(default_factory=lambda: float(os.getenv("TREND_MIN_CHANGE_DOMAIN", "50")))
    # Collaboration (feature 18): remind assignees this many days before the due date.
    reminder_days: int = field(default_factory=lambda: int(os.getenv("REMINDER_DAYS", "3")))
    # Parsing and chat (feature 19): OCR for scanned PDF pages, and the model that streams chat answers.
    enable_ocr: bool = field(default_factory=lambda: _bool(os.getenv("ENABLE_OCR"), True))
    ocr_dpi: int = field(default_factory=lambda: int(os.getenv("OCR_DPI", "200")))
    # Feature 23: in-memory caches of embeddings and reranker scores (entries; 0 = off).
    embed_cache_size: int = field(default_factory=lambda: int(os.getenv("EMBED_CACHE_SIZE", "50000")))
    rerank_cache_size: int = field(default_factory=lambda: int(os.getenv("RERANK_CACHE_SIZE", "50000")))
    # Local LLM grades (temperature 0, so the same input gives the same grade); 0 switches the cache off.
    # Feature 33: "redis" shares the embedding, reranker and grade caches between processes through REDIS_URL.
    cache_backend: str = field(default_factory=lambda: os.getenv("CACHE_BACKEND", "memory").lower())
    shared_cache_ttl: int = field(default_factory=lambda: int(os.getenv("SHARED_CACHE_TTL", str(7 * 24 * 3600))))
    grade_cache_size: int = field(default_factory=lambda: int(os.getenv("GRADE_CACHE_SIZE", "20000")))
    # "thread": parse in the API process; "rq": queue on Redis for a separate worker (docker compose `worker`).
    # Feature 26: tracing (OpenTelemetry over OTLP/HTTP, and/or Langfuse) and Prometheus metrics.
    enable_tracing: bool = field(default_factory=lambda: _bool(os.getenv("ENABLE_TRACING")))
    otel_service_name: str = field(default_factory=lambda: os.getenv("OTEL_SERVICE_NAME", "cyberai-api"))
    otlp_endpoint: str = field(default_factory=lambda: os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", ""))
    langfuse_host: str = field(default_factory=lambda: os.getenv("LANGFUSE_HOST", ""))
    langfuse_public_key: str = field(default_factory=lambda: os.getenv("LANGFUSE_PUBLIC_KEY", ""))
    langfuse_secret_key: str = field(default_factory=lambda: os.getenv("LANGFUSE_SECRET_KEY", ""), repr=False)
    metrics_token: str = field(default_factory=lambda: os.getenv("METRICS_TOKEN", ""), repr=False)
    cost_per_cpu_hour: float = field(default_factory=lambda: float(os.getenv("COST_PER_CPU_HOUR", "0")))
    # Feature 35: API processes per container (app/serve.py), and the threads each one gives the embedding
    # and reranker models (by default the CPUs shared out between the processes, so they do not oversubscribe).
    web_concurrency: int = field(default_factory=lambda: max(1, int(os.getenv("WEB_CONCURRENCY", "1"))))
    model_threads_override: int | None = field(
        default_factory=lambda: int(os.environ["MODEL_THREADS"]) if os.getenv("MODEL_THREADS") else None
    )
    job_queue: str = field(default_factory=lambda: os.getenv("JOB_QUEUE", "thread"))
    parse_workers: int = field(default_factory=lambda: int(os.getenv("PARSE_WORKERS", "1")))
    # Parse every upload inside the request, even when the client asks for a background job.
    # For serverless hosts, where a job's thread and the client's polls may land on different instances.
    sync_uploads: bool = field(default_factory=lambda: _bool(os.getenv("SYNC_UPLOADS")))
    # Feature 34: how an RQ worker gets the upload. "redis" sends the encrypted file with the job (no shared
    # disk, so workers can run on other machines); "volume" reads it from a DATA_DIR shared with the API.
    job_payload: str = field(default_factory=lambda: os.getenv("JOB_PAYLOAD", "redis").lower())
    job_payload_ttl: int = field(default_factory=lambda: int(os.getenv("JOB_PAYLOAD_TTL", "86400")))
    enable_chat_llm: bool = field(default_factory=lambda: _bool(os.getenv("ENABLE_CHAT_LLM"), True))
    # Redaction (feature 21): remove personal data and secrets before indexing and before any model sees text.
    enable_redaction: bool = field(default_factory=lambda: _bool(os.getenv("ENABLE_REDACTION"), True))
    redaction_threshold: float = field(default_factory=lambda: float(os.getenv("REDACTION_THRESHOLD", "0.4")))
    redaction_spacy_model: str = field(default_factory=lambda: os.getenv("REDACTION_SPACY_MODEL", "en_core_web_lg"))
    # Presidio (names, addresses and other free-text personal data) needs a spaCy model. Without it, redaction
    # still removes secrets, keys, card numbers and pattern-shaped data (the serverless demo runs this way).
    redaction_presidio: bool = field(default_factory=lambda: _bool(os.getenv("REDACTION_PRESIDIO"), True))
    # Prompt-injection guard (feature 22): heuristics plus a local classifier on untrusted text sent to models.
    enable_injection_guard: bool = field(default_factory=lambda: _bool(os.getenv("ENABLE_INJECTION_GUARD"), True))
    enable_injection_classifier: bool = field(
        default_factory=lambda: _bool(os.getenv("ENABLE_INJECTION_CLASSIFIER"), True)
    )
    injection_threshold: float = field(default_factory=lambda: float(os.getenv("INJECTION_THRESHOLD", "0.99")))
    injection_threads: int = field(default_factory=lambda: int(os.getenv("INJECTION_THREADS", "1")))
    # Knowledge graph (feature 7): Neo4j when set, otherwise an in-memory graph.
    neo4j_uri: str = field(default_factory=lambda: os.getenv("NEO4J_URI", ""))
    neo4j_user: str = field(default_factory=lambda: os.getenv("NEO4J_USER", "neo4j"))
    neo4j_password: str = field(default_factory=lambda: os.getenv("NEO4J_PASSWORD", ""), repr=False)
    # Let the API download the CISA KEV / FIRST EPSS feeds on request (otherwise: scripts/refresh_threat_intel.py).
    enable_intel_refresh: bool = field(default_factory=lambda: _bool(os.getenv("ENABLE_INTEL_REFRESH")))
    # Tailored threat feed (feature 13): vendor advisory RSS/Atom feeds, and the CVSS floor for non-KEV CVEs.
    intel_advisory_feeds: tuple[str, ...] = field(
        default_factory=lambda: tuple(
            u.strip()
            for u in os.getenv(
                "INTEL_ADVISORY_FEEDS",
                "https://filestore.fortinet.com/fortiguard/rss/ir.xml,"
                "https://sec.cloudapps.cisco.com/security/center/psirtrss20/CiscoSecurityAdvisory.xml,"
                "https://api.msrc.microsoft.com/update-guide/rss",
            ).split(",")
            if u.strip()
        )
    )
    intel_min_cvss: float = field(default_factory=lambda: float(os.getenv("INTEL_MIN_CVSS", "7.0")))
    nvd_api_key: str | None = field(default_factory=lambda: _env("NVD_API_KEY"), repr=False)
    # Live verification (feature 12): let the API run read-only AWS checks with its own credentials.
    enable_aws_verification: bool = field(default_factory=lambda: _bool(os.getenv("ENABLE_AWS_VERIFICATION")))
    grader_threads: int = field(default_factory=lambda: int(os.getenv("GRADER_THREADS", "4")))
    grader_confidence_threshold: float = field(
        default_factory=lambda: float(os.getenv("GRADER_CONFIDENCE_THRESHOLD", "0.7"))
    )
    model_cache_dir_override: str | None = field(default_factory=lambda: _env("MODEL_CACHE_DIR"))

    # --- Encryption at rest (Fernet key, 32 url-safe base64-encoded bytes) ---
    data_encryption_key: str | None = field(default_factory=lambda: _env("DATA_ENCRYPTION_KEY"))

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def model_threads(self) -> int | None:
        if self.model_threads_override:
            return self.model_threads_override
        if self.web_concurrency > 1:
            return max(1, (os.cpu_count() or 1) // self.web_concurrency)
        return None  # one process: the runtime's default (every core)

    @property
    def model_cache_dir(self) -> Path:
        return Path(self.model_cache_dir_override) if self.model_cache_dir_override else self.data_dir / "models"

    @property
    def sqlalchemy_url(self) -> str:
        url = self.database_url
        if not url:
            return f"sqlite:///{self.data_dir / 'cyberai.db'}"
        # Hosted Postgres providers hand out postgres:// or postgresql:// URLs; the driver installed is psycopg 3.
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url[len(prefix) :]
        return url


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    return settings
