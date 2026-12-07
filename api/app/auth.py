"""Authentication: verify Clerk session tokens (RS256 JWTs) on every request.

Tenant isolation is derived from the token: the active Clerk organisation
(``org_id`` or ``o.id`` claim) or, for users without an organisation, a personal
workspace keyed by the user id.
"""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass
from functools import lru_cache

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import get_settings

logger = logging.getLogger(__name__)
_bearer = HTTPBearer(auto_error=False)
_ALGORITHMS = ["RS256"]


@dataclass(frozen=True)
class Principal:
    user_id: str
    org_id: str | None = None

    @property
    def tenant_id(self) -> str:
        return self.org_id or f"user:{self.user_id}"

    @property
    def tenant_key(self) -> str:
        """Filesystem-safe, non-reversible tenant identifier."""
        return hashlib.sha256(self.tenant_id.encode()).hexdigest()[:32]


DEV_PRINCIPAL = Principal(user_id="dev_user", org_id="dev_org")
# DEMO_MODE: the random session id a browser keeps (frontend lib/auth.tsx), a UUID.
_DEMO_SESSION = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def demo_principal(session: str) -> Principal:
    """A workspace of its own for each demo session, so demo visitors never see each other's data."""
    session = session.strip().lower()
    if not _DEMO_SESSION.fullmatch(session):
        raise _unauthorized("Demo session required")
    return Principal(user_id=f"demo:{session}", org_id=f"demo:{session}")


def _unauthorized(detail: str = "Not authenticated") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED, detail=detail, headers={"WWW-Authenticate": "Bearer"}
    )


@lru_cache(maxsize=1)
def _jwks_client(url: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(url, cache_keys=True, lifespan=3600)


def reset() -> None:
    _jwks_client.cache_clear()


def _signing_key(token: str):
    settings = get_settings()
    if settings.clerk_jwt_key:
        return settings.clerk_jwt_key
    if settings.clerk_jwks_url:
        return _jwks_client(settings.clerk_jwks_url).get_signing_key_from_jwt(token).key
    logger.error("No CLERK_JWT_KEY or CLERK_JWKS_URL configured; rejecting all tokens")
    raise _unauthorized("Authentication is not configured")


def verify_token(token: str) -> Principal:
    """Validate signature, expiry, issuer and authorised party; return the caller."""
    settings = get_settings()
    try:
        claims = jwt.decode(
            token,
            key=_signing_key(token),
            algorithms=_ALGORITHMS,
            issuer=settings.clerk_issuer,
            options={"require": ["exp", "sub"], "verify_aud": False},
            leeway=5,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise _unauthorized("Invalid or expired token") from exc

    azp = claims.get("azp")
    if settings.clerk_authorized_parties and azp not in settings.clerk_authorized_parties:
        raise _unauthorized("Token was issued for another origin")

    org_id = claims.get("org_id") or (claims.get("o") or {}).get("id")
    return Principal(user_id=str(claims["sub"]), org_id=org_id)


async def require_principal(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> Principal:
    """FastAPI dependency: the authenticated caller (401 otherwise)."""
    if credentials and credentials.scheme.lower() == "bearer":
        principal = verify_token(credentials.credentials)
    elif get_settings().demo_mode:
        principal = demo_principal(request.headers.get("x-demo-session", ""))
    elif get_settings().auth_disabled:
        principal = DEV_PRINCIPAL
    else:
        raise _unauthorized()
    request.state.principal = principal
    return principal
