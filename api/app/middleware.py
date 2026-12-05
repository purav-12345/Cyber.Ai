"""HTTP middleware: security headers, request size guard and audit logging."""

from __future__ import annotations

import time

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app import telemetry
from app.config import get_settings
from app.services import audit

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Cross-Origin-Resource-Policy": "same-site",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}
# The API serves JSON only; the interactive docs need scripts from a CDN.
API_CSP = "default-src 'none'; frame-ancestors 'none'"
_DOCS_PATHS = ("/docs", "/redoc", "/openapi.json")
# Allowance for multipart framing on top of the file itself.
_MULTIPART_OVERHEAD = 64 * 1024


def _record(request: Request, status: int, started: float) -> str:
    """Request metrics by route template (``/jobs/{job_id}``), never by raw path, to keep labels few."""
    route = getattr(request.scope.get("route"), "path", None) or "unmatched"
    telemetry.record_request(route, request.method, status, time.perf_counter() - started)
    return route


class SecurityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        started = time.perf_counter()
        settings = get_settings()

        length = request.headers.get("content-length")
        with telemetry.tracer().start_as_current_span(f"{request.method} request") as span:
            try:
                if length and length.isdigit() and int(length) > settings.max_upload_bytes + _MULTIPART_OVERHEAD:
                    response: Response = JSONResponse({"detail": "Request body too large"}, status_code=413)
                else:
                    response = await call_next(request)
            except Exception:
                _record(request, 500, started)
                raise
            route = _record(request, response.status_code, started)
            span.update_name(f"{request.method} {route}")
            span.set_attribute("http.route", route)
            span.set_attribute("http.response.status_code", response.status_code)

        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        if not request.url.path.startswith(_DOCS_PATHS):
            response.headers.setdefault("Content-Security-Policy", API_CSP)
        if request.url.scheme == "https":
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")

        principal = getattr(request.state, "principal", None)
        if principal is not None:
            audit.record(
                method=request.method,
                path=request.url.path,
                status_code=response.status_code,
                duration_ms=(time.perf_counter() - started) * 1000,
                tenant_id=principal.tenant_id,
                user_id=principal.user_id,
                client_ip=request.client.host if request.client else None,
            )
        return response
