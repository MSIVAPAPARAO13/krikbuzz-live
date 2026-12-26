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
from pathlib import Path
from urllib.parse import quote_plus, urlsplit

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url

_BACKEND_DIR = Path(__file__).resolve().parents[2]
_ROOT_DIR = _BACKEND_DIR.parent
_ENV_FILES = (str(_ROOT_DIR / ".env"), str(_BACKEND_DIR / ".env"))


class Settings(BaseSettings):
    """Application settings loaded from the environment."""

    model_config = SettingsConfigDict(
        env_file=_ENV_FILES,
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

    # AI provider configuration (never log or expose API keys)
    ai_provider: str = "gemini"
    gemini_api_key: SecretStr | None = None
    ai_api_key: SecretStr | None = None
    ai_moderation_model: str = "gemini-2.5-flash-lite"
    ai_commentary_model: str = "gemini-2.5-flash-lite"
    ai_ask_model: str = "gemini-2.5-flash"
    ai_timeout_seconds: float = 5.0
    ai_max_retries: int = 2

    # Background commentary worker & rate limiting
    commentary_worker_concurrency: int = 2
    commentary_queue_size: int = 256
    chat_rate_limit_max_messages: int = 5
    chat_rate_limit_window_seconds: int = 10
    ask_rate_limit_max_requests: int = 10
    ask_rate_limit_window_seconds: int = 60
    trusted_proxy_ips: list[str] = []

    # JWT access tokens. The secret is a SecretStr so accidental logging of
    # settings never renders it; no usable secret is ever hardcoded or given
    # an insecure fallback. Token functions raise a configuration error when
    # the secret is missing, empty or shorter than 32 characters.
    jwt_secret_key: SecretStr | None = None
    jwt_access_token_expire_minutes: int = 30

    # PostgreSQL: either explicit parts (recommended) or a ready-made URL.
    db_host: str = "localhost"
    db_port: int | None = 5432
    db_name: str = "krikbuzz"
    db_user: str = "postgres"
    db_password: str | None = None
    database_url: str | None = None

    @field_validator("db_port", mode="before")
    @classmethod
    def _validate_db_port(cls, value):
        """Allow explicit empty env values to be handled safely without crashing int()."""
        if value is None:
            return None
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return None
            try:
                port = int(stripped)
            except ValueError:
                raise ValueError("DB_PORT must be an integer between 1 and 65535.") from None
        elif isinstance(value, bool):
            raise ValueError("DB_PORT must be an integer between 1 and 65535.")
        elif isinstance(value, int):
            port = value
        else:
            raise ValueError("DB_PORT must be an integer between 1 and 65535.")
        if not 1 <= port <= 65535:
            raise ValueError("DB_PORT must be between 1 and 65535.")
        return port

    @staticmethod
    def _validate_database_url(raw_url: str) -> str:
        """Validate and normalize a PostgreSQL URL without leaking credentials."""
        url = raw_url.strip()
        parsed = urlsplit(url)
        allowed_schemes = {
            "postgresql",
            "postgresql+psycopg",
            "postgres",
            "postgresql+psycopg2",
        }
        if parsed.scheme not in allowed_schemes:
            raise ValueError(
                "Invalid DATABASE_URL: unsupported or missing PostgreSQL scheme."
            )
        if parsed.scheme in {"postgres", "postgresql"}:
            url = f"postgresql+psycopg://{url.split('://', 1)[1]}"
            parsed = urlsplit(url)

        netloc = parsed.netloc
        if not netloc:
            raise ValueError("Invalid DATABASE_URL: missing host authority segment.")
        if "@" in netloc:
            if netloc.count("@") > 1:
                raise ValueError(
                    "Invalid DATABASE_URL: malformed credentials or unescaped '@' character."
                )
            hostport = netloc.rsplit("@", 1)[1]
        else:
            hostport = netloc

        if hostport.startswith("["):
            if "]" not in hostport:
                raise ValueError("Invalid DATABASE_URL: malformed IPv6 host.")
            _, after_bracket = hostport.split("]", 1)
            if after_bracket:
                if not after_bracket.startswith(":"):
                    raise ValueError("Invalid DATABASE_URL: malformed host:port segment.")
                port_part = after_bracket[1:]
                if not port_part:
                    raise ValueError(
                        "Invalid DATABASE_URL: database port is empty after ':'."
                    )
                if not port_part.isdigit() or not (1 <= int(port_part) <= 65535):
                    raise ValueError(
                        "Invalid DATABASE_URL: database port must be between 1 and 65535."
                    )
        elif ":" in hostport:
            if hostport.count(":") > 1:
                raise ValueError("Invalid DATABASE_URL: malformed host:port segment.")
            host_part, port_part = hostport.split(":", 1)
            if not host_part.strip():
                raise ValueError("Invalid DATABASE_URL: database host is missing.")
            if not port_part:
                raise ValueError(
                    "Invalid DATABASE_URL: database port is empty after ':'."
                )
            if not port_part.isdigit() or not (1 <= int(port_part) <= 65535):
                raise ValueError(
                    "Invalid DATABASE_URL: database port must be between 1 and 65535."
                )
        elif not hostport.strip():
            raise ValueError("Invalid DATABASE_URL: database host is missing.")

        if not parsed.path.lstrip("/"):
            raise ValueError("Invalid DATABASE_URL: database name is missing in path.")

        try:
            make_url(url)
        except Exception:
            raise ValueError(
                "Invalid DATABASE_URL: malformed PostgreSQL connection string."
            ) from None
        return url

    def __repr__(self) -> str:  # pragma: no cover - safety guard for logs
        """Never render raw settings (which contain connection credentials)."""
        return "Settings(<redacted>)"

    def effective_ai_api_key(self) -> str | None:
        """Return configured AI provider API key without exposing it in logs."""
        secret = self.gemini_api_key or self.ai_api_key
        if secret is None:
            return None
        val = secret.get_secret_value().strip()
        if not val or val.startswith("REPLACE_WITH"):
            return None
        return val

    def effective_database_url(self) -> str:
        """Return the validated SQLAlchemy URL, preferring component-based settings.

        Raises:
            RuntimeError: when neither DB_PASSWORD nor DATABASE_URL is set.
            ValueError: when database parts or DATABASE_URL are malformed.
        """
        if self.db_password is not None and self.db_password.strip() != "":
            host = self.db_host.strip()
            name = self.db_name.strip()
            user = self.db_user.strip()
            if not host or any(ch in host for ch in ":/@ \t\r\n"):
                raise ValueError(
                    "Invalid database configuration: DB_HOST must be a valid non-empty hostname."
                )
            if not name or not user:
                raise ValueError(
                    "Invalid database configuration: DB_NAME and DB_USER must be non-empty."
                )
            if self.db_port is None or not (1 <= self.db_port <= 65535):
                raise ValueError(
                    "Invalid database configuration: DB_PORT must be an integer between 1 and 65535."
                )
            url = (
                "postgresql+psycopg://"
                f"{quote_plus(user)}:{quote_plus(self.db_password)}"
                f"@{host}:{self.db_port}/{quote_plus(name)}"
            )
            return self._validate_database_url(url)
        if self.database_url and self.database_url.strip():
            return self._validate_database_url(self.database_url)
        raise RuntimeError(
            "No database configuration: set DB_HOST/DB_PORT/DB_NAME/DB_USER/"
            "DB_PASSWORD (preferred) or DATABASE_URL in the environment or "
            "backend/.env."
        )


@lru_cache
def get_settings() -> Settings:
    """Return the cached application settings instance."""
    return Settings()
