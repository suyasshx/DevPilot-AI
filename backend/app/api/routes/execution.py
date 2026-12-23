"""
DevPilot AI - Test Runs and Execution Telemetry API Routes.
Provides endpoints for querying past execution sessions, inspecting granular test results,
triggering regression reruns, and streaming live execution telemetry via Server-Sent Events (SSE).
"""

import json
import logging
from typing import AsyncGenerator, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ...db.session import get_db, get_session_factory
from ...models.execution import ExecutionLog
from ...schemas.errors import errors
from ...schemas.execution import (
    PaginatedTestRunsResponse,
    TestRunDetailResponse,
    PaginatedTestResultsResponse,
    TestResultResponse,
    TestRunRerunRequest,
)
from ...schemas.workflow import RunStartedResponse, RunStartRequest
from ...services.execution_service import ExecutionService
from ...services.run_manager import TooManyRuns, run_manager
from ...services.spec_service import spec_service
from ...services.workflow_service import create_run, execute_run
from ...services.telemetry_broadcaster import telemetry_broadcaster
from ...services.demo_service import demo_target_token_for_url
from ..dependencies import get_project_or_404

logger = logging.getLogger(__name__)

# Every route requires the caller to own (or administer) {project_id}.
router = APIRouter(
    prefix="/projects/{project_id}/runs",
    tags=["Test Execution & Telemetry"],
    dependencies=[Depends(get_project_or_404)],
    responses=errors(404),
)


_TERMINAL_RUN_STATUSES = {"completed", "failed", "cancelled"}
_MAX_REPLAY_LOG_LINES = 2000
_MAX_LIVE_STREAM_SECONDS = 30 * 60


def _sse(event_type: str, data: dict) -> str:
    return f"event: {event_type}\ndata: {json.dumps(data)}\n\n"


async def _replay_finished_run(run_uuid: str, run_status: str, messages: list) -> AsyncGenerator[str, None]:
    for message in messages:
        yield _sse("log", {"message": message})
    yield _sse(run_status, {"run_uuid": run_uuid, "status": run_status})


async def _get_run_or_404(db: AsyncSession, project_id: str, run_id: str):
    """Resolve a run that belongs to this project (by id or run_uuid) or raise 404."""
    run_detail = await ExecutionService.get_run_detail(db=db, project_id=project_id, run_identifier=run_id)
    if not run_detail:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Test run not found.")
    return run_detail


@router.get(
    "",
    response_model=PaginatedTestRunsResponse,
    status_code=status.HTTP_200_OK,
    summary="List past test execution runs",
)
async def list_test_runs(
    project_id: str,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    status: Optional[str] = Query(None, max_length=20, description="Filter by status: queued, running, completed, failed"),
    db: AsyncSession = Depends(get_db),
) -> PaginatedTestRunsResponse:
    """Retrieve paginated test execution runs for a project with duration and pass rate aggregates."""
    return await ExecutionService.list_runs(
        db=db,
        project_id=project_id,
        skip=skip,
        limit=limit,
        status_filter=status,
    )


@router.post(
    "",
    response_model=RunStartedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Start a run over some endpoints or the whole API",
    responses=errors(400, 429),
)
async def start_run(
    project_id: str,
    request: RunStartRequest,
    db: AsyncSession = Depends(get_db),
    factory: async_sessionmaker[AsyncSession] = Depends(get_session_factory),
) -> RunStartedResponse:
    """Start testing in the background and return at once. Follow the run at `/runs/{id}/stream`."""
    endpoints = await spec_service.list_endpoints(db, project_id)
    if request.endpoint_ids is not None:
        wanted = set(request.endpoint_ids)
        endpoints = [e for e in endpoints if e.id in wanted]
        if len(endpoints) != len(wanted):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Endpoint not found.")
    if not endpoints:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Upload an API contract first.")
    await _require_capacity(db, project_id)

    credential = await demo_target_token_for_url(request.target_base_url, request.auth_token_override)
    run = await create_run(db, project_id, endpoints, request.target_base_url)
    run_manager.start(factory, run.id, lambda session, stored, emit: execute_run(
        session, stored, endpoints, request, credential, emit))
    return RunStartedResponse(id=run.id, run_uuid=run.run_uuid, status=run.status, endpoints=len(endpoints))


async def _require_capacity(db: AsyncSession, project_id: str) -> None:
    try:
        await run_manager.check_capacity(db, project_id)
    except TooManyRuns as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc))


@router.post(
    "/{run_id}/cancel",
    response_model=RunStartedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Stop a run in progress",
    responses=errors(409),
)
async def cancel_run(project_id: str, run_id: str, db: AsyncSession = Depends(get_db)) -> RunStartedResponse:
    """Stop a queued or running run. Results that were already stored are kept."""
    run = await _get_run_or_404(db, project_id, run_id)
    if run.status in _TERMINAL_RUN_STATUSES or not run_manager.cancel(run.id):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This run is not in progress.")
    return RunStartedResponse(id=run.id, run_uuid=run.run_uuid, status="cancelled", endpoints=0)


@router.get(
    "/{run_id}",
    response_model=TestRunDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Get detailed test run metrics and audit logs",
)
async def get_test_run(
    project_id: str,
    run_id: str,
    db: AsyncSession = Depends(get_db),
) -> TestRunDetailResponse:
    """Fetch complete telemetry for a single test run by database UUID or human-readable run_uuid."""
    return await _get_run_or_404(db, project_id, run_id)


@router.get(
    "/{run_id}/results",
    response_model=PaginatedTestResultsResponse,
    status_code=status.HTTP_200_OK,
    summary="List individual test case execution outcomes for a run",
)
async def list_run_test_results(
    project_id: str,
    run_id: str,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=200),
    status: Optional[str] = Query(None, max_length=20, description="Filter by status: passed, failed, error, skipped"),
    failure_category: Optional[str] = Query(
        None,
        max_length=40,
        description="Filter by 5-way taxonomy: none, generation_error, invalid_test, contract_violation, execution_error, infrastructure_failure",
    ),
    db: AsyncSession = Depends(get_db),
) -> PaginatedTestResultsResponse:
    """Fetch granular test case results with sanitized payloads, latency, and failure classifications."""
    run_detail = await _get_run_or_404(db, project_id, run_id)
    return await ExecutionService.list_run_results(
        db=db,
        run_id=run_detail.id,
        project_id=project_id,
        skip=skip,
        limit=limit,
        status_filter=status,
        failure_category_filter=failure_category,
    )


@router.get(
    "/{run_id}/results/{result_id}",
    response_model=TestResultResponse,
    status_code=status.HTTP_200_OK,
    summary="Get detailed evidentiary inspection for a single test execution",
)
async def get_test_result(
    project_id: str,
    run_id: str,
    result_id: str,
    db: AsyncSession = Depends(get_db),
) -> TestResultResponse:
    """Retrieve full evidentiary audit telemetry and assertion failure details for a single test."""
    # Resolve the run within this project first, then require the result to belong to it.
    run_detail = await _get_run_or_404(db, project_id, run_id)
    result = await ExecutionService.get_result_detail(db=db, result_id=result_id)
    if not result or result.run_id != run_detail.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Test result not found.",
        )
    return result


@router.post(
    "/{run_id}/rerun",
    response_model=TestRunDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Execute regression rerun for a test run",
    responses=errors(400),
)
async def rerun_test_run(
    project_id: str,
    run_id: str,
    request: TestRunRerunRequest,
    db: AsyncSession = Depends(get_db),
) -> TestRunDetailResponse:
    """
    Rerun tests from a prior execution session.
    When failed_only is True, selectively re-executes tests that failed or produced errors,
    producing a new tracked TestRun with parent lineage.
    """
    request = await _with_demo_token(db, project_id, run_id, request)
    try:
        new_run = await ExecutionService.rerun_run(
            db=db,
            project_id=project_id,
            run_identifier=run_id,
            request=request,
        )
    except ValueError as ve:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(ve))
    except Exception:
        logger.exception("Rerun failed for run %s in project %s", run_id, project_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to execute rerun.",
        )

    # Return detail of the newly created rerun
    rerun_detail = await ExecutionService.get_run_detail(db=db, project_id=project_id, run_identifier=new_run.id)
    return rerun_detail


async def _with_demo_token(db: AsyncSession, project_id: str, run_id: str, request: TestRunRerunRequest) -> TestRunRerunRequest:
    """Demo mode: reruns against the bundled sample API sign in automatically, like first runs."""
    source = await _get_run_or_404(db, project_id, run_id)
    token = await demo_target_token_for_url(request.target_base_url or source.target_base_url, request.auth_token_override)
    return request.model_copy(update={"auth_token_override": token}) if token else request


@router.post(
    "/{run_id}/rerun/start",
    response_model=RunStartedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Rerun a test run in the background",
    responses=errors(400, 429),
)
async def start_rerun(
    project_id: str,
    run_id: str,
    request: TestRunRerunRequest,
    db: AsyncSession = Depends(get_db),
    factory: async_sessionmaker[AsyncSession] = Depends(get_session_factory),
) -> RunStartedResponse:
    """Like `/rerun`, but returns at once. Follow the new run at `/runs/{id}/stream`."""
    request = await _with_demo_token(db, project_id, run_id, request)
    await _require_capacity(db, project_id)
    try:
        run = await ExecutionService.prepare_rerun(db, project_id, run_id, request)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    run_manager.start(factory, run.id, lambda session, stored, emit: ExecutionService.execute_rerun(
        session, stored, request, emit))
    return RunStartedResponse(id=run.id, run_uuid=run.run_uuid, status=run.status,
                              endpoints=len(run.summary_metrics["scope"]["endpoints"]))


@router.get(
    "/{run_id}/stream",
    summary="Stream live telemetry and execution logs via Server-Sent Events (SSE)",
)
async def stream_run_telemetry(
    project_id: str,
    run_id: str,
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    """
    Subscribes to live Server-Sent Events (SSE) for an active or completed test run.
    Yields historical log buffers followed by real-time execution logs, progress, and done events.
    """
    run_detail = await _get_run_or_404(db, project_id, run_id)

    if run_detail.status in _TERMINAL_RUN_STATUSES:
        # Finished runs (including ones from before a restart, when the in-memory buffer
        # is empty) are replayed from the database and the stream then closes.
        log_rows = (
            await db.execute(
                select(ExecutionLog.message)
                .where(ExecutionLog.run_id == run_detail.id)
                .order_by(ExecutionLog.timestamp.asc())
                .limit(_MAX_REPLAY_LOG_LINES)
            )
        ).scalars().all()
        stream_generator = _replay_finished_run(run_detail.run_uuid, run_detail.status, list(log_rows))
    else:
        stream_generator = telemetry_broadcaster.subscribe(
            run_id=run_detail.id, max_duration_seconds=_MAX_LIVE_STREAM_SECONDS
        )

    # A stream can stay open for minutes: give the database connection back first.
    await db.commit()
    return StreamingResponse(
        stream_generator,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
