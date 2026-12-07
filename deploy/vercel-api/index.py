"""Entry point of the demo API on Vercel (see pyproject.toml).

Defaults for a serverless demo; any of them can be overridden in the Vercel project's settings.
Only /tmp is writable, so documents and the SQLite database last as long as a function
instance does. Set DATABASE_URL (e.g. a free Postgres) to keep data across instances.
"""

import os

for name, value in {
    "DATA_DIR": "/tmp/cyberai",
    "DEMO_MODE": "1",
    "ENABLE_DENSE": "0",
    "ENABLE_RERANK": "0",
    "ENABLE_NLI": "0",
    "ENABLE_LLM": "0",
    "ENABLE_LLM_GRADER": "0",
    "ENABLE_CHAT_LLM": "0",
    "ENABLE_INJECTION_CLASSIFIER": "0",
    "ENABLE_REDACTION": "1",
    "REDACTION_PRESIDIO": "0",  # no spaCy model: secrets, keys, cards and patterns only
    "ENABLE_OCR": "0",
    "JOB_QUEUE": "thread",
    "PARSE_WORKERS": "1",
    "MAX_UPLOAD_MB": "4",
    "SYNC_UPLOADS": "1",
}.items():
    os.environ.setdefault(name, value)

from app.main import app  # noqa: E402

__all__ = ["app"]
