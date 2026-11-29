"""
DevPilot AI - Backend Main Application Entrypoint.
"""

import logging
from contextlib import asynccontextmanager
from typing import AsyncGenerator
from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .core.config import settings
from .core.middleware import RateLimitMiddleware, SecurityHeadersMiddleware
from .db.session import init_db
from .api.router import api_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan managing startup database initialization."""
    # Auto-initialize database tables on startup
    await init_db()
    yield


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
    auth_paths=[f"{settings.API_V1_PREFIX}/auth/login", f"{settings.API_V1_PREFIX}/auth/register"],
)
app.add_middleware(SecurityHeadersMiddleware, settings=settings)

# Mount API V1 routes
app.include_router(api_router, prefix=settings.API_V1_PREFIX)


@app.get("/", status_code=status.HTTP_200_OK, tags=["System"])
def root() -> dict:
    """Root metadata probe."""
    return {
        "service": settings.PROJECT_NAME,
        "status": "operational",
        "version": "1.0.0",
        "api_v1": settings.API_V1_PREFIX,
    }


@app.get("/health", status_code=status.HTTP_200_OK, tags=["System"])
def health() -> dict:
    """Service health probe."""
    return {"status": "healthy"}
