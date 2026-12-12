"""FastAPI application factory."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.config import get_settings
from app.middleware import SecurityMiddleware
from app.routers import (
    assessment,
    chat,
    contradictions,
    controls,
    coverage,
    documents,
    generation,
    graph,
    health,
    history,
    intel,
    plan,
    prefill,
    reports,
    review,
    risk,
    search,
    team,
    vendors,
    verification,
)

logger = logging.getLogger(__name__)


def create_app() -> FastAPI:
    settings = get_settings()
    logging.basicConfig(level=logging.INFO)
    if settings.auth_disabled:
        logger.warning("AUTH_DISABLED is set: unauthenticated requests are accepted. Never use in production.")
    if settings.demo_mode:
        logger.warning("DEMO_MODE is set: requests without a token get a per-browser demo workspace.")

    docs = settings.enable_docs

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        from app import telemetry

        telemetry.flush()  # export the last spans before the process exits

    app = FastAPI(
        lifespan=lifespan,
        title="Cyber.AI API",
        version=__version__,
        docs_url="/docs" if docs else None,
        redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None,
    )
    origins = [o for o in settings.cors_origins if o != "*"]
    if len(origins) != len(settings.cors_origins):
        logger.warning("Ignoring '*' in CORS_ORIGINS: wildcard origins are not allowed with credentials")
    app.add_middleware(SecurityMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Demo-Session"],
        max_age=600,
    )
    app.include_router(health.router)
    app.include_router(assessment.router)
    app.include_router(documents.router)
    app.include_router(search.router)
    app.include_router(controls.router)
    app.include_router(prefill.router)
    app.include_router(coverage.router)
    app.include_router(graph.router)
    app.include_router(risk.router)
    app.include_router(plan.router)
    app.include_router(contradictions.router)
    app.include_router(generation.router)
    app.include_router(verification.router)
    app.include_router(intel.router)
    app.include_router(vendors.router)
    app.include_router(vendors.portal)
    app.include_router(reports.router)
    app.include_router(history.router)
    app.include_router(review.router)
    app.include_router(team.router)
    app.include_router(chat.router)
    return app


app = create_app()
