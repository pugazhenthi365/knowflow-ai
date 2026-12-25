"""Programmatic access to the Alembic configuration (used by the CLI, health checks and tests)."""

from __future__ import annotations

from importlib.resources import files

from alembic.config import Config
from alembic.script import ScriptDirectory

from knowflow_api.core.config import Settings


def alembic_config(settings: Settings | None = None) -> Config:
    """An Alembic Config pointing at the migrations packaged inside ``knowflow_api``."""
    cfg = Config()
    cfg.set_main_option("script_location", str(files("knowflow_api") / "migrations"))
    if settings is not None:
        # '%' must be escaped for ConfigParser interpolation (URL-encoded passwords contain it).
        cfg.set_main_option("sqlalchemy.url", settings.database_url.get_secret_value().replace("%", "%%"))
    return cfg


def head_revision() -> str | None:
    return ScriptDirectory.from_config(alembic_config()).get_current_head()
