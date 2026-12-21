"""Environment-based application settings.

All runtime configuration is read from environment variables (with an
optional backend/.env file for local development). Credentials are never
hardcoded, settings objects are cached, and the settings repr is redacted so
connection strings cannot leak into logs.

Database URL handling:
- Preferred: set DB_HOST/DB_PORT/DB_NAME/DB_USER/DB_PASSWORD. The URL is then
  built here with percent-encoding for every credential component, so a
  password containing @, :, /, % or spaces always produces a valid URL.
- Alternative: set DATABASE_URL directly. Special characters in the password
  must then be percent-encoded by hand (e.g. @ becomes %40).
"""

from functools import lru_cache
from urllib.parse import quote_plus

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from the environment."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Application metadata
    app_name: str = "Krikbuzz Live"
    api_prefix: str = "/api"
    environment: str = "development"
    debug: bool = False
    log_level: str = "INFO"

    # CORS: origins allowed to call this API from a browser. Explicit origins
    # (never "*") so allow_credentials works for future authentication.
    cors_origins: list[str] = ["http://localhost:5173"]

    # Redis endpoint
    redis_url: str = "redis://localhost:6379/0"

    # JWT access tokens. The secret is a SecretStr so accidental logging of
    # settings never renders it; no usable secret is ever hardcoded or given
    # an insecure fallback. Token functions raise a configuration error when
    # the secret is missing, empty or shorter than 32 characters.
    jwt_secret_key: SecretStr | None = None
    jwt_access_token_expire_minutes: int = 30

    # PostgreSQL: either explicit parts (recommended) or a ready-made URL.
    db_host: str = "localhost"
    db_port: int = 5432
    db_name: str = "krikbuzz"
    db_user: str = "postgres"
    db_password: str | None = None
    database_url: str | None = None

    def __repr__(self) -> str:  # pragma: no cover - safety guard for logs
        """Never render raw settings (which contain connection credentials)."""
        return "Settings(<redacted>)"

    def effective_database_url(self) -> str:
        """Return the SQLAlchemy URL, preferring component-based settings.

        Raises:
            RuntimeError: when neither DB_PASSWORD nor DATABASE_URL is set.
        """
        if self.db_password is not None:
            return (
                "postgresql+psycopg://"
                f"{quote_plus(self.db_user)}:{quote_plus(self.db_password)}"
                f"@{self.db_host}:{self.db_port}/{self.db_name}"
            )
        if self.database_url:
            return self.database_url
        raise RuntimeError(
            "No database configuration: set DB_HOST/DB_PORT/DB_NAME/DB_USER/"
            "DB_PASSWORD (preferred) or DATABASE_URL in the environment or "
            "backend/.env."
        )


@lru_cache
def get_settings() -> Settings:
    """Return the cached application settings instance."""
    return Settings()
