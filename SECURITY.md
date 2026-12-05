# Security model

Cyber.AI processes sensitive infrastructure documents, so the API is built to fail closed.

## Controls

| Area (OWASP ASVS) | Control | Where |
|---|---|---|
| V2/V3 Authentication | Every endpoint except `/` and `/health` requires a Clerk session token (RS256 JWT). Signature, expiry, not-before, issuer and authorised party (`azp`) are verified; `alg: none` and other algorithms are rejected. | `api/app/auth.py` |
| V4 Access control | Data is partitioned per tenant: the active Clerk organisation, or a personal workspace per user. Stored files live under a hashed tenant directory; in-memory document context is keyed by tenant. | `api/app/auth.py`, `api/app/state.py`, `api/app/services/uploads.py` |
| V5 Validation and encoding | Request bodies have size limits; CSV exports neutralise formula injection. | `api/app/routers/assessment.py` |
| V12 Files | Allow-listed extensions checked against file signatures (magic bytes); size limit enforced on `Content-Length` and while streaming; server-generated file names (client names are never used as paths). | `api/app/services/uploads.py`, `api/app/middleware.py` |
| V6 Data protection | Uploaded documents are encrypted at rest with Fernet (AES-128-CBC + HMAC-SHA256), and so is every indexed passage and section heading stored in the database (only embeddings, offsets and file metadata are stored unencrypted). Built-in parsers work in memory; the LLM summariser and Docling get a plaintext copy in a private temporary directory that is deleted afterwards. Embedding, reranking and answer-grading models run locally (ONNX / llama.cpp on CPU), so document text and questionnaire answers are never sent to a third party. | `api/app/services/crypto.py`, `api/app/services/knowledge.py` |
| V7 Logging | Every authenticated request is written to the `audit_events` table (tenant, user, method, path, status, duration, client IP). Tokens and request bodies are never logged. | `api/app/middleware.py`, `api/app/services/audit.py` |
| V11 Abuse | Per-user fixed-window rate limiting (`RATE_LIMIT_PER_MINUTE`), shared through Redis when configured. | `api/app/ratelimit.py` |
| V14 Configuration | CORS allow-list (wildcards rejected); security headers (`nosniff`, `DENY` framing, `no-referrer`, `no-store`, CSP, HSTS over HTTPS); internal error details are not returned to clients; SecureBERT download pinned to a commit; retrieval models are fetched by name once into `MODEL_CACHE_DIR` (pre-populate it for air-gapped installs). | `api/app/main.py`, `api/app/middleware.py` |

## Verification

- `pytest -m security` runs the security regression suite (`api/tests/test_security.py`), one test per attack or control.
- CI runs Semgrep (`p/python`, `p/fastapi`, `p/owasp-top-ten`, `p/secrets`) and Bandit and fails on any finding.
- OWASP ZAP API scan: `zap-api-scan.py -t http://localhost:8000/openapi.json -f openapi` with an `Authorization` header (see the PR for feature 20 for the procedure).

## Production checklist

- Set `CLERK_JWKS_URL` (or `CLERK_JWT_KEY`), `CLERK_ISSUER` and `CLERK_AUTHORIZED_PARTIES`.
- Set `DATA_ENCRYPTION_KEY` from a secret manager (never rely on the generated development key).
- Set `CORS_ORIGINS` to the frontend's origin and `ENABLE_DOCS=0` if the API docs should not be public.
- Set `REDIS_URL` when running more than one API instance, so rate limits are shared.
- Never set `AUTH_DISABLED` outside local development.

## Reporting a vulnerability

Please open a private security advisory on GitHub rather than a public issue.
