"""Application factory.

Run locally with::

    uvicorn knowflow_api.main:create_app --factory --reload
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import Engine

from knowflow_api.ai.service import AiService, build_ai_service
from knowflow_api.api.router import api_router
from knowflow_api.core.config import APP_VERSION, Settings, get_settings
from knowflow_api.core.errors import UnhandledErrorMiddleware, register_error_handlers
from knowflow_api.core.logging import configure_logging
from knowflow_api.core.middleware import BodyLimitMiddleware, RequestIdMiddleware, SecurityHeadersMiddleware
from knowflow_api.core.request_context import REQUEST_ID_HEADER
from knowflow_api.db.session import create_db_engine, create_session_factory
from knowflow_api.security.csrf import CSRF_HEADER, CsrfMiddleware
from knowflow_api.security.passwords import Passwords
from knowflow_api.storage.backends import build_storage
from knowflow_api.storage.base import Storage

logger = logging.getLogger("knowflow.app")


def create_app(
    settings: Settings | None = None,
    *,
    engine: Engine | None = None,
    ai: AiService | None = None,
    storage: Storage | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.effective_log_format)
    db_engine = engine or create_db_engine(settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        logger.info(
            "API starting",
            extra={
                "environment": settings.environment,
                "database": settings.database_host,
                "version": APP_VERSION,
                "ai_provider": settings.ai_provider,
                "ai_configured": settings.ai_configured,
            },
        )
        yield
        if engine is None:  # only dispose engines this app created
            db_engine.dispose()
        logger.info("API stopped")

    docs_enabled = not settings.is_production
    app = FastAPI(
        title="KnowFlow AI API",
        version=APP_VERSION,
        lifespan=lifespan,
        docs_url="/api/docs" if docs_enabled else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if docs_enabled else None,
    )
    app.state.settings = settings
    app.state.engine = db_engine
    app.state.session_factory = create_session_factory(db_engine)
    # Cheaper Argon2 parameters only in the test environment (see security/passwords.py).
    app.state.passwords = Passwords(fast=settings.environment == "test")

    app.state.ai = ai or build_ai_service(settings, db_engine)
    app.state.storage = storage or build_storage(settings, db_engine)

    register_error_handlers(app)
    app.include_router(api_router)

    # Order: the last added runs outermost. Request flow:
    #   RequestId -> SecurityHeaders -> CORS -> CSRF -> BodyLimit -> UnhandledError -> routes
    # so every response, including CSRF rejections and unexpected 500s, carries the request ID,
    # the security headers and (for allowed origins) CORS headers the browser needs to read it.
    app.add_middleware(UnhandledErrorMiddleware)
    app.add_middleware(BodyLimitMiddleware, upload_limit=settings.max_upload_bytes)
    app.add_middleware(CsrfMiddleware, settings=settings)
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=["Content-Type", REQUEST_ID_HEADER, CSRF_HEADER],
            expose_headers=[REQUEST_ID_HEADER],
            max_age=600,
        )
    app.add_middleware(SecurityHeadersMiddleware, hsts=settings.is_production)
    app.add_middleware(RequestIdMiddleware)

    return app
