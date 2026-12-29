"""
DevPilot AI - Backend Main Application Entrypoint.
"""

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncGenerator
from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .core.config import settings
from .core.logging import RequestLoggingMiddleware, configure_logging
from .core.middleware import HeadRequestMiddleware, RateLimitMiddleware, SecurityHeadersMiddleware, rate_limiter
from .db.session import async_session_factory, check_database, engine, init_db
from .services.demo_service import demo_cleanup_loop
from .services.run_manager import close_interrupted_runs, run_manager
from .api.router import api_router
from .web import (
    SAMPLE_API_MOUNT_PATH,
    LoopbackOnlyMiddleware,
    add_frontend_routes,
    load_sample_api,
    sample_api_reset_interval,
    sample_api_reset_loop,
)

logger = logging.getLogger(__name__)
_sample_db = None
DEMO_CLEANUP_INTERVAL_SECONDS = 15 * 60


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan managing startup database initialization."""
    configure_logging()
    if settings.auto_create_tables:
        # Development/test convenience. Production applies Alembic migrations before start.
        await init_db()
    try:
        closed = await close_interrupted_runs(async_session_factory)
        if closed:
            logger.info("Closed %d runs that a restart interrupted", closed)
    except Exception:
        logger.exception("Could not close interrupted runs")  # e.g. migrations not applied yet; /healthz reports it
    await rate_limiter.startup()
    tasks = []
    if _sample_db is not None and sample_api_reset_interval() > 0:
        tasks.append(asyncio.create_task(sample_api_reset_loop(_sample_db, sample_api_reset_interval())))
    if settings.DEMO_MODE:
        tasks.append(asyncio.create_task(demo_cleanup_loop(DEMO_CLEANUP_INTERVAL_SECONDS)))
    try:
        yield
    finally:
        await run_manager.shutdown()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await rate_limiter.shutdown()
        # Close pooled database connections cleanly on shutdown (worker restarts, deploys).
        await engine.dispose()


app = FastAPI(
    title=settings.PROJECT_NAME,
    description=(
        "DevPilot AI: RAG-Powered AI-Assisted Test Automation Platform. "
        "Provides contract-grounded test generation, deterministic test validation, "
        "automated execution, and 5-way failure taxonomy classification."
    ),
    version="1.0.0",
    lifespan=lifespan,
    debug=settings.DEBUG,
    docs_url="/docs" if settings.docs_enabled else None,
    redoc_url="/redoc" if settings.docs_enabled else None,
    openapi_url="/openapi.json" if settings.docs_enabled else None,
)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Log unexpected errors server-side; never leak internals to the client."""
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": "Internal server error."},
    )


# Middleware order: the last one added runs first (outermost).
app.add_middleware(HeadRequestMiddleware)
# CORS: explicit origins only. Auth uses Bearer tokens (not cookies), so credentials are not needed.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
    max_age=600,
)
app.add_middleware(
    RateLimitMiddleware,
    settings=settings,
    auth_paths=[
        f"{settings.API_V1_PREFIX}/auth/login",
        f"{settings.API_V1_PREFIX}/auth/register",
        f"{settings.API_V1_PREFIX}/auth/demo",
        f"{settings.API_V1_PREFIX}/auth/change-password",
        f"{settings.API_V1_PREFIX}/auth/password-reset/",
        f"{settings.API_V1_PREFIX}/auth/verify-email/",
    ],
)
app.add_middleware(SecurityHeadersMiddleware, settings=settings)
app.add_middleware(RequestLoggingMiddleware)

# Mount API V1 routes
app.include_router(api_router, prefix=settings.API_V1_PREFIX)

# Single-process demo hosting: the sample target API runs inside this server.
if settings.DEMO_MOUNT_SAMPLE_API:
    _sample_dir = Path(settings.SAMPLE_API_DIR) if settings.SAMPLE_API_DIR else Path(__file__).resolve().parents[2] / "sample-api"
    _sample_app, _sample_db = load_sample_api(_sample_dir)
    app.mount(SAMPLE_API_MOUNT_PATH, _sample_app)
    # Only the agent on this machine may reach the demo target (its admin password is public).
    app.add_middleware(LoopbackOnlyMiddleware, prefix=SAMPLE_API_MOUNT_PATH, blocked=("/admin",))


def root() -> dict:
    """Root metadata probe."""
    return {
        "service": settings.PROJECT_NAME,
        "status": "operational",
        "version": "1.0.0",
        "api_v1": settings.API_V1_PREFIX,
    }


# When this server hosts the dashboard, "/" is the dashboard instead of this JSON probe.
if not settings.SERVE_FRONTEND_DIR:
    app.get("/", status_code=status.HTTP_200_OK, tags=["System"])(root)


@app.get(f"{settings.API_V1_PREFIX}/meta", tags=["System"])
def public_meta() -> dict:
    """Public, non-sensitive settings the dashboard needs before sign-in."""
    return {
        "demo_mode": settings.DEMO_MODE,
        "demo_target_base_url": settings.DEMO_TARGET_BASE_URL if settings.DEMO_MODE else None,
        "registration_open": settings.ALLOW_REGISTRATION,
    }


@app.get("/health/live", status_code=status.HTTP_200_OK, tags=["System"])
def liveness() -> dict:
    """Liveness probe: the process is up and serving requests."""
    return {"status": "alive"}


@app.get("/health", tags=["System"])
@app.get("/health/ready", tags=["System"])
@app.get("/healthz", tags=["System"])
async def readiness() -> JSONResponse:
    """Readiness probe: verifies the database answers a query. Returns 503 if not."""
    checks = {"database": await check_database()}
    healthy = all(v == "ok" for v in checks.values())
    return JSONResponse(
        status_code=status.HTTP_200_OK if healthy else status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"status": "healthy" if healthy else "unhealthy", "checks": checks},
    )


# Serve the built dashboard last, so every API route and mount above takes precedence.
if settings.SERVE_FRONTEND_DIR:
    add_frontend_routes(app, Path(settings.SERVE_FRONTEND_DIR))
