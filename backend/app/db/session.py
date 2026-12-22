"""
DevPilot AI - Asynchronous Database Engine and Session Management.
"""

import asyncio
import logging
from typing import AsyncGenerator
from sqlalchemy import event, inspect, text
from sqlalchemy.schema import CreateColumn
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

def tune_sqlite(connection, _record) -> None:
    """Let requests read while a background run writes, and wait briefly for a busy database."""
    cursor = connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA busy_timeout=10000")
    cursor.close()


if settings.DATABASE_URL.lower().startswith("sqlite"):
    event.listen(engine.sync_engine, "connect", tune_sqlite)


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


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Dependency for work that outlives the request, such as background runs."""
    return async_session_factory


def _add_missing_columns(sync_conn) -> None:
    """Development convenience: add columns that newer models define but an older local
    database lacks (create_all only creates missing *tables*). Only columns that can be
    added safely (nullable or with a server default) are added; production uses Alembic.
    """
    inspector = inspect(sync_conn)
    if inspector.has_table("alembic_version"):
        # Alembic manages this database: adding columns here would make its migrations fail.
        logger.info("Database is managed by Alembic; run 'alembic upgrade head' for schema changes.")
        return
    for table in Base.metadata.sorted_tables:
        if not inspector.has_table(table.name):
            continue
        existing = {c["name"] for c in inspector.get_columns(table.name)}
        for column in table.columns:
            if column.name in existing:
                continue
            if not (column.nullable or column.server_default is not None):
                logger.warning(
                    "Column %s.%s is missing and can't be added automatically; recreate the "
                    "development database or run Alembic migrations.", table.name, column.name,
                )
                continue
            ddl = CreateColumn(column).compile(dialect=sync_conn.dialect)
            sync_conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN {ddl}'))
            logger.info("Added missing column %s.%s to the development database", table.name, column.name)


async def init_db() -> None:
    """Initialize database tables (and add newly introduced columns in development)."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.run_sync(_add_missing_columns)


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
