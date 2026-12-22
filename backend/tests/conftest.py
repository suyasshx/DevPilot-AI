"""
DevPilot AI - PyTest Configuration and Fixtures for Backend Tests.
"""

import sys
import os
import json
import tempfile
from typing import AsyncGenerator, Generator
import pytest
from sqlalchemy import event
from sqlalchemy.pool import NullPool
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from fastapi.testclient import TestClient

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
WORKSPACE_ROOT = os.path.abspath(os.path.join(BACKEND_DIR, ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

# Real bcrypt cost makes every sign-up in the suite take a third of a second.
os.environ.setdefault("BCRYPT_ROUNDS", "4")
os.environ.setdefault("SAMPLE_API_BCRYPT_ROUNDS", "4")

from app.main import app
from app.models import Base
from app.db.session import get_db, get_session_factory, tune_sqlite
from app.core.middleware import rate_limiter

TEST_USER_PASSWORD = "Test-Passw0rd!"

# Isolated test engine: a throwaway SQLite file by default (background runs need a connection of
# their own, which an in-memory database can't give them). Set TEST_DATABASE_URL to run the
# suite against PostgreSQL (e.g. postgresql+asyncpg://user:pass@localhost:5432/devpilot_test).
TEST_DB_URL = os.environ.get("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{tempfile.mkdtemp()}/test.db"
if TEST_DB_URL.startswith("sqlite"):
    test_engine = create_async_engine(TEST_DB_URL, echo=False, poolclass=NullPool)
    event.listen(test_engine.sync_engine, "connect", tune_sqlite)
else:
    # NullPool: each asyncio.run() in the fixtures gets a fresh event loop.
    test_engine = create_async_engine(TEST_DB_URL, echo=False, poolclass=NullPool)
test_session_factory = async_sessionmaker(
    bind=test_engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


@pytest.fixture
def sample_spec_content() -> str:
    """Load the official sample e-commerce OpenAPI JSON specification."""
    spec_path = os.path.join(WORKSPACE_ROOT, "sample-api", "openapi", "sample_ecommerce_spec.json")
    with open(spec_path, "r", encoding="utf-8") as f:
        return f.read()


@pytest.fixture
async def async_db() -> AsyncGenerator[AsyncSession, None]:
    """Provide an isolated, freshly-initialized database session per test."""
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with test_session_factory() as session:
        yield session

    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest.fixture
def client(sample_spec_content: str) -> Generator[TestClient, None, None]:
    """TestClient with overridden database dependency using test engine."""
    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        async with test_session_factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_session_factory] = lambda: test_session_factory

    # Create tables before starting client
    import asyncio

    async def _init() -> None:
        async with test_engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    asyncio.run(_init())

    rate_limiter.reset()
    with TestClient(app, raise_server_exceptions=False) as c:
        # All non-auth API routes require login: register a user and send its token by default.
        resp = c.post(
            "/api/v1/auth/register",
            json={"email": "owner@example.com", "username": "owner", "password": TEST_USER_PASSWORD},
        )
        assert resp.status_code == 201, resp.text
        c.headers["Authorization"] = f"Bearer {resp.json()['access_token']}"
        yield c

    app.dependency_overrides.clear()
    rate_limiter.reset()

    async def _drop() -> None:
        async with test_engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)

    asyncio.run(_drop())


@pytest.fixture(scope="session")
def _hotel_server():
    from tests.hotel import Hotel

    hotel = Hotel()
    yield hotel
    hotel.server.should_exit = True


@pytest.fixture
def hotel(_hotel_server):
    """A live target API with clean data and no bugs switched on."""
    _hotel_server.api.reset()
    yield _hotel_server
    _hotel_server.api.reset()
