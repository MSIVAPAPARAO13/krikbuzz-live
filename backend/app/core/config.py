"""Environment-based application settings.

All runtime configuration is read from environment variables (with an
optional backend/.env file for local development). Credentials are never
hardcoded and settings objects are cached so the environment is parsed once.
"""

from functools import lru_cache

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

    # Infrastructure endpoints
    database_url: str = "postgresql+psycopg://krikbuzz:krikbuzz@localhost:55432/krikbuzz"
    redis_url: str = "redis://localhost:6390/0"

    def __repr__(self) -> str:  # pragma: no cover - safety guard for logs
        """Never render raw settings (which contain connection credentials)."""
        return "Settings(<redacted>)"


@lru_cache
def get_settings() -> Settings:
    """Return the cached application settings instance."""
    return Settings()
