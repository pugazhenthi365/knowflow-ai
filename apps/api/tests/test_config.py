from __future__ import annotations

import pytest
from knowflow_api.core.config import DEVELOPMENT_SECRET_KEY, ConfigError, load_settings

from tests.conftest import PRODUCTION, TEST_SECRET_KEY, make_settings

SECRET_URL = "postgresql://app:s3cr3t-pa55@db.example.com:5432/knowflow"


def test_plain_postgres_urls_use_the_psycopg_driver() -> None:
    for url in ("postgres://u:p@h/db", "postgresql://u:p@h/db"):
        s = make_settings(database_url=url)
        assert s.database_url.get_secret_value() == "postgresql+psycopg://u:p@h/db"


def test_non_postgres_urls_are_rejected() -> None:
    with pytest.raises(ValueError, match="PostgreSQL"):
        make_settings(database_url="mysql://u:p@h/db")


def test_missing_database_url_names_the_variable(monkeypatch: pytest.MonkeyPatch, tmp_path: object) -> None:
    monkeypatch.chdir(tmp_path)  # no .env file
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ConfigError, match="DATABASE_URL"):
        load_settings()


def test_config_errors_never_echo_secret_values(monkeypatch: pytest.MonkeyPatch, tmp_path: object) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATABASE_URL", SECRET_URL)
    monkeypatch.setenv("LOG_LEVEL", "LOUD")
    with pytest.raises(ConfigError) as exc:
        load_settings()
    assert "LOG_LEVEL" in str(exc.value)
    assert "s3cr3t" not in str(exc.value)


def test_secret_url_is_hidden_in_repr_and_host_summary() -> None:
    s = make_settings(database_url=SECRET_URL)
    assert "s3cr3t" not in repr(s)
    assert s.database_host == "db.example.com:5432/knowflow"


@pytest.mark.parametrize(
    "origins",
    ["*", "http://localhost:5173/app", "localhost:5173", "ftp://example.com", "https://a.com?x=1"],
)
def test_invalid_cors_origins_are_rejected(origins: str) -> None:
    with pytest.raises(ValueError):
        make_settings(cors_origins=origins)


def test_cors_origins_are_split_and_trailing_slashes_removed() -> None:
    s = make_settings(cors_origins=" http://localhost:5173/ , https://app.example.com ")
    assert s.cors_origins == ["http://localhost:5173", "https://app.example.com"]


def test_production_requires_https_origins() -> None:
    with pytest.raises(ValueError, match="https"):
        make_settings(**{**PRODUCTION, "cors_origins": "http://app.example.com"})
    with pytest.raises(ValueError, match="WEB_APP_URL"):
        make_settings(**{**PRODUCTION, "web_app_url": "http://app.example.com"})
    assert make_settings(**PRODUCTION).is_production


def test_production_refuses_the_development_secret_and_outbox_email() -> None:
    with pytest.raises(ValueError, match="SECRET_KEY"):
        make_settings(**PRODUCTION, secret_key=DEVELOPMENT_SECRET_KEY)
    with pytest.raises(ValueError, match="EMAIL_BACKEND=smtp"):
        make_settings(**{**PRODUCTION, "email_backend": "outbox"})


def test_secret_key_must_be_long() -> None:
    with pytest.raises(ValueError, match="at least 32"):
        make_settings(secret_key="short")


def test_cookie_settings_by_environment() -> None:
    dev = make_settings()
    assert (dev.cookie_secure, dev.session_cookie_name) == (False, "kf_session")
    assert dev.csrf_cookie_name == "kf_csrf"
    prod = make_settings(**PRODUCTION, secret_key=TEST_SECRET_KEY)
    assert (prod.cookie_secure, prod.session_cookie_name) == (True, "__Host-kf_session")
    assert prod.trusted_origins == frozenset({"https://app.example.com"})


def test_log_format_defaults_by_environment() -> None:
    assert make_settings(environment="development", log_format=None).effective_log_format == "console"
    assert make_settings(**PRODUCTION, log_format=None).effective_log_format == "json"
    assert make_settings(environment="development", log_format="json").effective_log_format == "json"
