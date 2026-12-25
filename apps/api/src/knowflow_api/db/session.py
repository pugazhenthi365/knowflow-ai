"""Engine and session factory.

SQLAlchemy 2 in synchronous mode with psycopg 3. FastAPI runs sync dependencies and
endpoints in its thread pool, and the worker is a plain loop, so one code path serves both.
"""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import Request
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from knowflow_api.core.config import Settings


def create_db_engine(settings: Settings) -> Engine:
    return create_engine(
        settings.database_url.get_secret_value(),
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_pre_ping=True,  # survives Neon/Render closing idle connections
        pool_recycle=300,
        connect_args={"connect_timeout": settings.db_connect_timeout_seconds},
        echo=False,  # never log SQL statements
        hide_parameters=True,  # keep values (passwords, document text) out of error messages and logs
    )


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db(request: Request) -> Iterator[Session]:
    """FastAPI dependency: one session per request, always closed."""
    factory: sessionmaker[Session] = request.app.state.session_factory
    session = factory()
    try:
        yield session
    finally:
        session.close()
