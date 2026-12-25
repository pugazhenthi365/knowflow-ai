"""The migrations build the exact schema the models describe, on a clean database, and reverse cleanly."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from knowflow_api.core.config import Settings
from knowflow_api.db.base import Base
from knowflow_api.db.migrations import alembic_config, head_revision
from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.engine import make_url

from tests.conftest import make_settings

EXPECTED_TABLES = {
    "users",
    "sessions",
    "workspaces",
    "workspace_memberships",
    "document_collections",
    "collection_memberships",
    "documents",
    "document_chunks",
    "conversations",
    "messages",
    "feedback",
    "jobs",
    "audit_events",
    # Phase 2
    "auth_tokens",
    "workspace_invitations",
    "rate_limit_buckets",
    # Phases 3 to 5
    "stored_files",
    "ai_calls",
    "evaluation_runs",
}


@pytest.fixture
def scratch(settings: Settings) -> Iterator[tuple[Settings, Engine]]:
    """A brand-new empty database, dropped afterwards."""
    base = make_url(settings.database_url.get_secret_value())
    name = f"{base.database}_migrations"
    admin = create_engine(base.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    scratch_settings = make_settings(
        database_url=base.set(database=name).render_as_string(hide_password=False)
    )
    eng = create_engine(scratch_settings.database_url.get_secret_value())
    try:
        yield scratch_settings, eng
    finally:
        eng.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


def test_single_head_revision() -> None:
    assert head_revision() == "0005"


def test_upgrade_on_a_clean_database_creates_the_schema(scratch: tuple[Settings, Engine]) -> None:
    scratch_settings, eng = scratch
    command.upgrade(alembic_config(scratch_settings), "head")

    inspector = inspect(eng)
    assert set(inspector.get_table_names()) == EXPECTED_TABLES | {"alembic_version"}
    with eng.connect() as conn:
        assert conn.execute(text("SELECT extversion FROM pg_extension WHERE extname='vector'")).scalar_one()
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0005"
        index_def = conn.execute(
            text("SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_document_chunks_embedding_hnsw_768'")
        ).scalar_one()
    assert "USING hnsw" in index_def and "vector_cosine_ops" in index_def


def test_models_and_migrations_have_no_differences(scratch: tuple[Settings, Engine]) -> None:
    scratch_settings, eng = scratch
    command.upgrade(alembic_config(scratch_settings), "head")
    with eng.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)
    assert diff == []


def test_downgrade_to_base_and_upgrade_again(scratch: tuple[Settings, Engine]) -> None:
    scratch_settings, eng = scratch
    cfg = alembic_config(scratch_settings)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
    assert set(inspect(eng).get_table_names()) == {"alembic_version"}
    command.upgrade(cfg, "head")
    assert set(inspect(eng).get_table_names()) >= EXPECTED_TABLES
