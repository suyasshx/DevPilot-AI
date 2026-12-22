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
    # When True, accounts must confirm their email address before they can sign in.
    REQUIRE_EMAIL_VERIFICATION: bool = False
    PASSWORD_RESET_TOKEN_MINUTES: int = Field(default=30, ge=5, le=24 * 60)
    EMAIL_VERIFY_TOKEN_HOURS: int = Field(default=48, ge=1, le=24 * 14)

    # Public URL of the dashboard, used to build links in emails (e.g. https://devpilot.example.com)
    PUBLIC_BASE_URL: str = "http://localhost:3000"

    # ------------------------------------------------------------------
    # Outgoing email (password reset / verification). If SMTP_HOST is empty, emails are
    # not sent; in development the link is logged instead so you can test locally.
    # ------------------------------------------------------------------
    SMTP_HOST: Optional[str] = None
    SMTP_PORT: int = 587
    SMTP_USERNAME: Optional[str] = None
    SMTP_PASSWORD: Optional[str] = None
    SMTP_FROM: str = "DevPilot AI <no-reply@localhost>"
    # "starttls" (port 587), "ssl" (port 465) or "none" (local relay only)
    SMTP_SECURITY: str = "starttls"

    # Create tables automatically on startup (handy for development and tests).
    # Production runs Alembic migrations instead. Defaults to on outside production.
    AUTO_CREATE_TABLES: Optional[bool] = None

    # ------------------------------------------------------------------
    # Rate limiting (per client IP, in-memory, per process)
    # ------------------------------------------------------------------
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_DEFAULT_PER_MINUTE: int = Field(default=120, ge=1)
    RATE_LIMIT_AUTH_PER_MINUTE: int = Field(default=10, ge=1)
    # Optional shared store so limits hold across several workers/servers, e.g. redis://redis:6379/0.
    # Without it, limits are per process.
    REDIS_URL: Optional[str] = None
    # Only enable when the backend is reachable exclusively through a reverse proxy
    # that sets X-Real-IP. Otherwise clients could spoof their IP.
    TRUST_PROXY_HEADERS: bool = False

    # ------------------------------------------------------------------
    # Public demo mode (portfolio / live demo deployments)
    # ------------------------------------------------------------------
    # Adds a "Try the live demo" button that creates a throwaway account pre-loaded with a
    # showcase project. Demo accounts are deleted after DEMO_ACCOUNT_TTL_HOURS.
    DEMO_MODE: bool = False
    DEMO_ACCOUNT_TTL_HOURS: int = Field(default=24, ge=1, le=24 * 30)
    DEMO_MAX_ACCOUNTS: int = Field(default=500, ge=1)
    # The bundled sample target API the demo tests against, and the account the agent
    # signs in with (public demo credentials of the sample API). Defaults to the mounted
    # copy (DEMO_MOUNT_SAMPLE_API) on this server, otherwise to http://127.0.0.1:8001.
    DEMO_TARGET_BASE_URL: Optional[str] = None
    # Run the sample API inside this process at /sample-api (single-process demo hosting).
    DEMO_MOUNT_SAMPLE_API: bool = False
    SAMPLE_API_DIR: Optional[str] = None
    # Serve the built dashboard (e.g. ../frontend/dist) from this process.
    SERVE_FRONTEND_DIR: Optional[str] = None
    # Port this server listens on (set by hosting platforms); used for the mounted sample API URL.
    PORT: int = 8000
    DEMO_TARGET_USERNAME: str = "qa_user"
    DEMO_TARGET_PASSWORD: str = "SecretPass123!"
    # Where the showcase spec and knowledge documents live (defaults to the repository layout).
    DEMO_DATA_DIR: Optional[str] = None

    # Logging: "json" (one JSON object per line, for log collectors) or "text"
    LOG_FORMAT: str = "json"
    LOG_LEVEL: str = "INFO"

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

    # Background runs in this process: how many execute at once, and how many may wait.
    MAX_CONCURRENT_RUNS: int = Field(default=3, ge=1, le=50)
    MAX_QUEUED_RUNS: int = Field(default=20, ge=1, le=1000)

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

    @property
    def auto_create_tables(self) -> bool:
        if self.AUTO_CREATE_TABLES is not None:
            return self.AUTO_CREATE_TABLES
        return not self.is_production

    @property
    def email_enabled(self) -> bool:
        return bool(self.SMTP_HOST)

    @model_validator(mode="after")
    def _validate_security(self) -> "Settings":
        # Treat blank / quoted-empty values (e.g. GROQ_API_KEY="") as unset.
        if self.GROQ_API_KEY is not None and self.GROQ_API_KEY.strip().strip("\"'") == "":
            self.GROQ_API_KEY = None
        if self.SECRET_KEY is not None and self.SECRET_KEY.strip().strip("\"'") == "":
            self.SECRET_KEY = None
        for name in ("SMTP_HOST", "SMTP_USERNAME", "SMTP_PASSWORD", "REDIS_URL"):
            value = getattr(self, name)
            if value is not None and value.strip().strip("\"'") == "":
                setattr(self, name, None)
        self.PUBLIC_BASE_URL = self.PUBLIC_BASE_URL.rstrip("/")
        if not self.DEMO_TARGET_BASE_URL:
            self.DEMO_TARGET_BASE_URL = (
                f"http://127.0.0.1:{self.PORT}/sample-api" if self.DEMO_MOUNT_SAMPLE_API else "http://127.0.0.1:8001"
            )
        if self.SMTP_SECURITY not in ("starttls", "ssl", "none"):
            raise ValueError("SMTP_SECURITY must be one of: starttls, ssl, none.")
        if self.REQUIRE_EMAIL_VERIFICATION and not self.SMTP_HOST and self.is_production:
            raise ValueError("REQUIRE_EMAIL_VERIFICATION needs SMTP_HOST to be configured.")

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
