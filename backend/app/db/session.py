"""
DevPilot AI - Asynchronous Database Engine and Session Management.
"""

import asyncio
import logging
from typing import AsyncGenerator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from ..core.config import settings
from .base import Base

# Engine configuration depending on dialect
connect_args = {}
if "sqlite" in settings.DATABASE_URL.lower():
    connect_args["check_same_thread"] = False

logger = logging.getLogger(__name__)

_engine_kwargs = {}
if not settings.DATABASE_URL.lower().startswith("sqlite"):
    # Server databases: recycle stale connections and bound the pool.
    _engine_kwargs.update(pool_pre_ping=True, pool_size=10, max_overflow=20, pool_recycle=1800)

engine = create_async_engine(
    settings.DATABASE_URL,
    echo=False,
    connect_args=connect_args,
    future=True,
    **_engine_kwargs,
)

async_session_factory = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Dependency providing an async database session per request."""
    async with async_session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def init_db() -> None:
    """Initialize database tables."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def check_database(timeout_seconds: float = 3.0) -> str:
    """Return "ok" if the database answers a trivial query, else "unavailable"."""
    try:
        async with asyncio.timeout(timeout_seconds):
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        return "ok"
    except Exception:
        logger.exception("Database health check failed")
        return "unavailable"
