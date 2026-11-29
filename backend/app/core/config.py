"""
DevPilot AI - Backend Configuration Settings.
Loads application settings from environment variables or .env file.
"""

import logging
import secrets
from typing import List, Optional
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

_MIN_SECRET_KEY_LENGTH = 32


class Settings(BaseSettings):
    """Application settings with environment variable overrides."""

    PROJECT_NAME: str = "DevPilot AI"
    API_V1_PREFIX: str = "/api/v1"
    ENVIRONMENT: str = "development"
    # Debug mode is OFF unless explicitly enabled. It is never allowed in production.
    DEBUG: bool = False

    # Interactive API docs (/docs, /redoc, /openapi.json).
    # Defaults to enabled outside production and disabled in production.
    ENABLE_DOCS: Optional[bool] = None

    # Database configuration: defaults to SQLite for local development, can be set to PostgreSQL
    DATABASE_URL: str = Field(
        default="sqlite+aiosqlite:///./devpilot.db",
        description="Async database connection string (SQLite or PostgreSQL with pgvector)",
    )

    # ------------------------------------------------------------------
    # Authentication
    # ------------------------------------------------------------------
    # Secret used to sign JWT access tokens. REQUIRED in production.
    # Generate one with: python -c "import secrets; print(secrets.token_urlsafe(64))"
    SECRET_KEY: Optional[str] = None
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=60, ge=1, le=24 * 60)
    # Set to False to stop new sign-ups once your accounts exist.
    ALLOW_REGISTRATION: bool = True
    BCRYPT_ROUNDS: int = Field(default=12, ge=4, le=16)

    # ------------------------------------------------------------------
    # Rate limiting (per client IP, in-memory, per process)
    # ------------------------------------------------------------------
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_DEFAULT_PER_MINUTE: int = Field(default=120, ge=1)
    RATE_LIMIT_AUTH_PER_MINUTE: int = Field(default=10, ge=1)
    # Only enable when the backend is reachable exclusively through a reverse proxy
    # (e.g. the bundled nginx) that sets X-Real-IP. Otherwise clients could spoof their IP.
    TRUST_PROXY_HEADERS: bool = False

    # CORS configuration (explicit origins only; "*" is rejected)
    CORS_ORIGINS: List[str] = [
        "http://localhost:3000",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]

    # Target API allowlist (Security & SSRF Guardrail)
    ALLOWED_TARGET_HOSTS: List[str] = [
        "localhost",
        "127.0.0.1",
        "testserver",
    ]

    # LLM configuration (Groq)
    GROQ_API_KEY: Optional[str] = None
    GROQ_MODEL: str = "llama-3.3-70b-versatile"
    LLM_TEMPERATURE: float = 0.1
    LLM_MAX_RETRIES: int = 2

    # Upload constraints
    MAX_SPEC_FILE_SIZE_BYTES: int = 10 * 1024 * 1024  # 10 MB limit
    MAX_KNOWLEDGE_FILE_SIZE_BYTES: int = 2 * 1024 * 1024  # 2 MB limit

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT.strip().lower() in ("production", "prod")

    @property
    def is_postgres(self) -> bool:
        """Return True if configured database is PostgreSQL."""
        return "postgres" in self.DATABASE_URL.lower()

    @property
    def docs_enabled(self) -> bool:
        if self.ENABLE_DOCS is not None:
            return self.ENABLE_DOCS
        return not self.is_production

    @model_validator(mode="after")
    def _validate_security(self) -> "Settings":
        # Treat blank / quoted-empty values (e.g. GROQ_API_KEY="") as unset.
        if self.GROQ_API_KEY is not None and self.GROQ_API_KEY.strip().strip("\"'") == "":
            self.GROQ_API_KEY = None
        if self.SECRET_KEY is not None and self.SECRET_KEY.strip().strip("\"'") == "":
            self.SECRET_KEY = None

        if "*" in self.CORS_ORIGINS:
            raise ValueError("CORS_ORIGINS must list explicit origins; '*' is not allowed.")

        if self.JWT_ALGORITHM not in ("HS256", "HS384", "HS512"):
            raise ValueError("JWT_ALGORITHM must be one of HS256, HS384, HS512.")

        if self.is_production:
            if self.DEBUG:
                raise ValueError("DEBUG must be False when ENVIRONMENT=production.")
            if not self.SECRET_KEY or len(self.SECRET_KEY) < _MIN_SECRET_KEY_LENGTH:
                raise ValueError(
                    f"SECRET_KEY must be set to a random value of at least {_MIN_SECRET_KEY_LENGTH} "
                    "characters when ENVIRONMENT=production."
                )
        elif not self.SECRET_KEY:
            # Development convenience: ephemeral key (all tokens become invalid on restart).
            self.SECRET_KEY = secrets.token_urlsafe(64)
            logger.warning(
                "SECRET_KEY is not set; using a temporary random key. "
                "Set SECRET_KEY in your .env so logins survive restarts."
            )
        elif len(self.SECRET_KEY) < _MIN_SECRET_KEY_LENGTH:
            logger.warning("SECRET_KEY is shorter than %d characters; use a longer random value.", _MIN_SECRET_KEY_LENGTH)
        return self


settings = Settings()
