"""
DevPilot AI - Runs that continue after the request that started them.

Runs execute as tasks in this process, a few at a time. Their state lives in the database, so any
request can read it; live events come from the in-memory broadcaster.
"""

import asyncio
import logging
from datetime import timedelta
from typing import Awaitable, Callable, Dict, List

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..core.config import settings
from ..db.base import utc_now
from ..models.execution import ExecutionLog, TestRun
from .telemetry_broadcaster import telemetry_broadcaster
from .workflow_service import Emit

logger = logging.getLogger(__name__)

ACTIVE = ("queued", "running")
MAX_ACTIVE_PER_PROJECT = 2
# With several server processes, another one may still be working on a recent run.
STALE_AFTER = timedelta(hours=1)

Job = Callable[[AsyncSession, TestRun, Emit], Awaitable[object]]


class TooManyRuns(Exception):
    """The project, or the server, already has enough runs in progress."""


class RunManager:
    def __init__(self) -> None:
        self._tasks: Dict[str, asyncio.Task] = {}
        self._slots: asyncio.Semaphore | None = None

    async def check_capacity(self, db: AsyncSession, project_id: str) -> None:
        active = (await db.execute(
            select(func.count(TestRun.id)).where(TestRun.project_id == project_id, TestRun.status.in_(ACTIVE)))).scalar_one()
        if active >= MAX_ACTIVE_PER_PROJECT:
            raise TooManyRuns("This project already has runs in progress. Wait for one to finish or cancel it.")
        if len(self._tasks) >= settings.MAX_CONCURRENT_RUNS + settings.MAX_QUEUED_RUNS:
            raise TooManyRuns("The server is busy with other runs. Try again in a minute.")

    def start(self, factory: async_sessionmaker[AsyncSession], run_id: str, job: Job) -> None:
        """Run `job(db, run, emit)` in the background with its own database session."""
        if self._slots is None:
            self._slots = asyncio.Semaphore(settings.MAX_CONCURRENT_RUNS)
        task = asyncio.create_task(self._work(factory, run_id, job), name=f"run-{run_id}")
        self._tasks[run_id] = task
        task.add_done_callback(lambda _: self._tasks.pop(run_id, None))

    async def _work(self, factory: async_sessionmaker[AsyncSession], run_id: str, job: Job) -> None:
        def emit(event_type: str, data: dict) -> None:
            telemetry_broadcaster.emit(run_id, event_type, data)

        try:
            async with self._slots, factory() as db:
                run = await db.get(TestRun, run_id)
                if run is None or run.status != "queued":
                    return
                await job(db, run, emit)
        except asyncio.CancelledError:
            pass  # the final state is written below; a cancelled run is not an error
        except Exception as exc:
            logger.warning("Run %s failed: %s", run_id, exc)
        finally:
            status, summary = await asyncio.shield(self._final_state(factory, run_id))
            emit(status, summary)

    @staticmethod
    async def _final_state(factory: async_sessionmaker[AsyncSession], run_id: str) -> tuple:
        """The stored outcome. A run that never got to record one (cancelled while queued) is closed here."""
        async with factory() as db:
            run = await db.get(TestRun, run_id)
            if run is None:
                return "failed", {"status": "failed"}
            if run.status in ACTIVE:
                run.status, run.completed_at = "cancelled", utc_now()
                db.add(ExecutionLog(run_id=run_id, log_level="INFO", message="[STOPPED] The run was cancelled."))
                await db.commit()
            metrics = {k: v for k, v in (run.summary_metrics or {}).items() if k != "coverage"}
            coverage = (run.summary_metrics or {}).get("coverage")
            if coverage:
                metrics["coverage"] = {k: v for k, v in coverage.items() if k != "endpoints"}
            return run.status, {"run_uuid": run.run_uuid, "status": run.status, "metrics": metrics}

    def cancel(self, run_id: str) -> bool:
        """Stop a run this process is working on."""
        task = self._tasks.get(run_id)
        return bool(task and task.cancel())

    async def shutdown(self) -> None:
        tasks: List[asyncio.Task] = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._slots = None


async def close_interrupted_runs(factory: async_sessionmaker[AsyncSession]) -> int:
    """On startup: runs that a restart cut off will never finish, so mark them failed."""
    stmt = update(TestRun).where(TestRun.status.in_(ACTIVE)).values(status="failed", completed_at=utc_now())
    if settings.is_postgres:
        stmt = stmt.where(TestRun.created_at < utc_now() - STALE_AFTER)
    async with factory() as db:
        result = await db.execute(stmt)
        await db.commit()
        return result.rowcount or 0


run_manager = RunManager()
