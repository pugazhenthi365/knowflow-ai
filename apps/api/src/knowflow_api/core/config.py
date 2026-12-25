"""Environment-based configuration.

All settings come from environment variables (optionally a local ``.env`` file).
They are validated once at startup; an invalid configuration stops the process
with a message that names the offending variables but never echoes their values.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from knowflow_api.db.base import SUPPORTED_EMBEDDING_DIMENSIONS

Environment = Literal["development", "test", "production"]
LogFormat = Literal["json", "console"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR"]
EmailBackend = Literal["outbox", "smtp"]
AiProvider = Literal["gemini", "mock"]
StorageBackend = Literal["local", "database"]

# Value shipped in .env.example for local development; refused in production.
DEVELOPMENT_SECRET_KEY = "dev-only-insecure-secret-key-change-me-0123456789"  # noqa: S105 (public on purpose)

APP_NAME = "knowflow-api"
APP_VERSION = "1.0.0"


class ConfigError(RuntimeError):
    """Raised when the environment does not describe a valid configuration."""


def _normalise_database_url(url: str) -> str:
    """Use the psycopg 3 driver for plain ``postgres://`` / ``postgresql://`` URLs (Neon, Render)."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    environment: Environment = "development"
    database_url: SecretStr
    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)
    log_level: LogLevel = "INFO"
    log_format: LogFormat | None = None
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=5, ge=0, le=50)
    db_connect_timeout_seconds: int = Field(default=5, ge=1, le=60)

    # Signs CSRF tokens. Required; at least 32 characters; must be unique per environment.
    secret_key: SecretStr
    # Public URL of the web app: links in emails, and an allowed Origin for CSRF checks.
    web_app_url: str = "http://localhost:5173"
    session_idle_timeout_minutes: int = Field(default=7 * 24 * 60, ge=5, le=90 * 24 * 60)
    session_absolute_timeout_days: int = Field(default=30, ge=1, le=365)
    # Number of reverse proxies in front of the API whose X-Forwarded-For entries are trusted.
    trusted_proxy_hops: int = Field(default=0, ge=0, le=5)

    email_backend: EmailBackend = "outbox"
    mail_outbox_dir: str = ".outbox"
    email_from: str = "KnowFlow AI <no-reply@knowflow.local>"
    smtp_host: str | None = None
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_starttls: bool = True

    # Uploaded files. "local" needs a directory both the API and the worker can reach; "database"
    # stores the bytes in PostgreSQL for hosts without a shared disk (Render).
    storage_backend: StorageBackend = "local"
    storage_dir: str = ".storage"
    max_upload_mb: int = Field(default=20, ge=1, le=100)
    max_document_pages: int = Field(default=1000, ge=1, le=10_000)
    max_document_chunks: int = Field(default=3000, ge=1, le=20_000)
    chunk_size_chars: int = Field(default=1400, ge=200, le=8000)
    chunk_overlap_chars: int = Field(default=200, ge=0, le=2000)

    # AI provider (server-side only). "mock" is deterministic and offline: tests and demos.
    ai_provider: AiProvider = "gemini"
    gemini_api_key: SecretStr | None = None
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    gemini_generation_model: str = Field(default="gemini-helium", pattern=r"^[A-Za-z0-9._-]{1,80}$")
    gemini_embedding_model: str = Field(default="gemini-embedding-2", pattern=r"^[A-Za-z0-9._-]{1,80}$")
    embedding_dimensions: int = 768
    embedding_batch_size: int = Field(default=50, ge=1, le=100)
    ai_timeout_seconds: float = Field(default=30.0, gt=0, le=300)
    # Writing an answer takes much longer than an embedding.
    ai_generation_timeout_seconds: float = Field(default=55.0, gt=0, le=300)
    ai_max_retries: int = Field(default=2, ge=0, le=5)
    # How much the model thinks before it answers. "default" leaves the choice to the model.
    gemini_thinking_level: Literal["default", "low", "high"] = "low"
    ai_max_output_tokens: int = Field(default=4096, ge=256, le=65_536)

    # Retrieval and answers
    retrieval_candidates: int = Field(default=30, ge=5, le=200)
    retrieval_top_k: int = Field(default=6, ge=1, le=20)
    # Cosine similarity below which a chunk is not evidence. Unset = a default per provider.
    retrieval_min_similarity: float | None = Field(default=None, ge=0, le=1)
    context_max_chars: int = Field(default=9000, ge=1000, le=100_000)
    history_max_messages: int = Field(default=6, ge=0, le=40)
    chat_requests_per_hour: int = Field(default=60, ge=1, le=10_000)

    # Bearer token for GET /api/metrics (Prometheus text). Unset = the endpoint does not exist.
    metrics_token: SecretStr | None = None

    @field_validator("database_url", mode="before")
    @classmethod
    def _validate_database_url(cls, value: object) -> object:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("must be set to a PostgreSQL connection URL")
        url = _normalise_database_url(value.strip())
        if not url.startswith("postgresql+psycopg://"):
            raise ValueError("must be a PostgreSQL URL (postgresql://...)")
        return url

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if value is None:
            return []
        if isinstance(value, str):
            return [part.strip().rstrip("/") for part in value.split(",") if part.strip()]
        return value

    @field_validator("cors_origins")
    @classmethod
    def _validate_origins(cls, origins: list[str]) -> list[str]:
        for origin in origins:
            if origin == "*":
                raise ValueError("'*' is not allowed because the API uses credentialed (cookie) requests")
            parts = urlsplit(origin)
            if parts.scheme not in ("http", "https") or not parts.netloc or parts.path or parts.query:
                raise ValueError(f"'{origin}' is not an origin (expected scheme://host[:port])")
        return origins

    @field_validator("secret_key")
    @classmethod
    def _validate_secret_key(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32:
            raise ValueError("must be at least 32 characters")
        return value

    @field_validator(
        "gemini_api_key",
        "metrics_token",
        "log_format",
        "retrieval_min_similarity",
        "smtp_host",
        "smtp_username",
        "smtp_password",
        mode="before",
    )
    @classmethod
    def _empty_is_unset(cls, value: object) -> object:
        """``NAME=`` in a .env file means "not set"."""
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("embedding_dimensions")
    @classmethod
    def _validate_dimensions(cls, value: int) -> int:
        if value not in SUPPORTED_EMBEDDING_DIMENSIONS:
            raise ValueError(f"must be one of {', '.join(map(str, SUPPORTED_EMBEDDING_DIMENSIONS))}")
        return value

    @field_validator("web_app_url", mode="before")
    @classmethod
    def _validate_web_app_url(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.strip().rstrip("/")
            parts = urlsplit(value)
            if parts.scheme not in ("http", "https") or not parts.netloc or parts.path or parts.query:
                raise ValueError("must be an origin such as https://app.example.com")
        return value

    @model_validator(mode="after")
    def _consistent(self) -> Settings:
        if self.chunk_overlap_chars > self.chunk_size_chars // 2:
            raise ValueError("CHUNK_OVERLAP_CHARS must be at most half of CHUNK_SIZE_CHARS")
        return self

    @model_validator(mode="after")
    def _production_rules(self) -> Settings:
        if self.environment == "production":
            insecure = [o for o in self.cors_origins if not o.startswith("https://")]
            if insecure:
                raise ValueError("CORS_ORIGINS must use https:// in production")
            if not self.web_app_url.startswith("https://"):
                raise ValueError("WEB_APP_URL must use https:// in production")
            if self.secret_key.get_secret_value() == DEVELOPMENT_SECRET_KEY:
                raise ValueError("SECRET_KEY must be changed from the development value in production")
            if self.email_backend != "smtp" or not self.smtp_host:
                raise ValueError("production requires EMAIL_BACKEND=smtp and SMTP_HOST")
            if self.ai_provider == "mock":
                raise ValueError("AI_PROVIDER=mock is for development and tests, not production")
            if not self.gemini_base_url.startswith("https://"):
                raise ValueError("GEMINI_BASE_URL must use https:// in production")
            if self.metrics_token and len(self.metrics_token.get_secret_value()) < 24:
                raise ValueError("METRICS_TOKEN must be at least 24 characters in production")
        return self

    @property
    def ai_configured(self) -> bool:
        return self.ai_provider == "mock" or self.gemini_api_key is not None

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def cookie_secure(self) -> bool:
        """Secure cookies in production (HTTPS). Local development runs on plain http://localhost."""
        return self.is_production

    @property
    def session_cookie_name(self) -> str:
        # The __Host- prefix makes the browser enforce Secure, Path=/ and no Domain attribute.
        return "__Host-kf_session" if self.cookie_secure else "kf_session"

    @property
    def csrf_cookie_name(self) -> str:
        return "__Host-kf_csrf" if self.cookie_secure else "kf_csrf"

    @property
    def trusted_origins(self) -> frozenset[str]:
        """Origins allowed to send state-changing requests (CSRF Origin check)."""
        return frozenset([*self.cors_origins, self.web_app_url])

    @property
    def effective_log_format(self) -> LogFormat:
        if self.log_format is not None:
            return self.log_format
        return "console" if self.environment == "development" else "json"

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def database_host(self) -> str:
        """Host and database name only, for logs (never the credentials)."""
        parts = urlsplit(self.database_url.get_secret_value())
        return f"{parts.hostname}:{parts.port or 5432}{parts.path}"


def load_settings() -> Settings:
    """Build settings from the environment, turning validation errors into a readable ConfigError."""
    try:
        return Settings()  # values come from the environment
    except ValidationError as exc:
        problems = []
        for error in exc.errors():
            field = ".".join(str(part) for part in error["loc"]) or "settings"
            problems.append(f"  - {field.upper()}: {error['msg']}")
        raise ConfigError("Invalid configuration:\n" + "\n".join(problems)) from None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()
