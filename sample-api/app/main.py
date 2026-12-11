"""
DevPilot AI - Sample Target E-Commerce API Main Application.
"""

import asyncio
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware

from .routes import (
    auth as auth_routes,
    users as users_routes,
    products as products_routes,
    orders as orders_routes,
    admin as admin_routes,
)

from .database import db as _db

# Optional periodic data reset (seconds) for shared public demos, so orders never exhaust
# stock and created users don't pile up. Defect toggles are left as they are.
_RESET_INTERVAL = int(os.environ.get("SAMPLE_API_RESET_INTERVAL_SECONDS", "0"))


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = None
    if _RESET_INTERVAL > 0:
        async def _reset_loop() -> None:
            while True:
                await asyncio.sleep(_RESET_INTERVAL)
                _db.reset()

        task = asyncio.create_task(_reset_loop())
    try:
        yield
    finally:
        if task:
            task.cancel()


app = FastAPI(
    lifespan=lifespan,
    title="DevPilot AI Sample E-Commerce Target API",
    description=(
        "Production-style target API simulating an EA gaming e-commerce platform. "
        "Provides realistic authentication, user profiles, inventory catalog, "
        "order processing, and configurable defect injection hooks for test automation evaluation."
    ),
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
)

# CORS: explicit origins only (comma-separated SAMPLE_API_CORS_ORIGINS). The DevPilot backend
# calls this API server-to-server, so browsers only need access from local tooling.
_cors_origins = [
    o.strip()
    for o in os.environ.get("SAMPLE_API_CORS_ORIGINS", "http://localhost:3000,http://localhost:5173").split(",")
    if o.strip() and o.strip() != "*"
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    if not request.url.path.startswith(("/docs", "/redoc")):
        response.headers.setdefault(
            "Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
        )
    return response

# Register routers
app.include_router(auth_routes.router)
app.include_router(users_routes.router)
app.include_router(products_routes.router)
app.include_router(orders_routes.router)
app.include_router(admin_routes.router)


@app.get("/", status_code=status.HTTP_200_OK, tags=["System"])
def root() -> dict:
    """Root metadata endpoint."""
    return {
        "service": "DevPilot AI Sample Target API",
        "status": "healthy",
        "version": "1.0.0",
        "documentation": "/docs",
        "openapi_spec": "/openapi.json",
    }


@app.get("/health", status_code=status.HTTP_200_OK, tags=["System"])
def health_check() -> dict:
    """Health check endpoint for container probes and test harness readiness."""
    return {
        "status": "healthy",
        "uptime": "operational",
    }
