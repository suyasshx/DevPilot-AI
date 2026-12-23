"""
DevPilot AI - Test Execution and Regression Rerun Service.
Manages querying test run telemetry, results inspection, and deterministic regression reruns.
"""

import asyncio
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, desc
from sqlalchemy.orm import selectinload

from ..models.execution import TestRun, TestResult
from ..models.test_case import TestCase
from ..models.spec import ApiEndpoint
from ..schemas.execution import (
    TestRunSummaryResponse,
    TestRunDetailResponse,
    TestResultResponse,
    ExecutionLogResponse,
    TestEvaluationResponse,
    TestRunRerunRequest,
    PaginatedTestRunsResponse,
    PaginatedTestResultsResponse,
)
from ..agent.executor import TargetNotAllowed, TestHarnessExecutor
from ..agent.metrics import classify, compute, merge_coverage
from ..agent.resources import ResourceResolver
from ..agent.runner import run_tests
from ..agent.tools import endpoint_meta
from ..db.base import utc_now
from .workflow_service import Emit, RunLog, create_run, finish_run, sibling_endpoints, stop_run, store_result

logger = logging.getLogger(__name__)


def _calc_duration(started_at: Optional[datetime], completed_at: Optional[datetime]) -> Optional[float]:
    if started_at and completed_at:
        return max(0.0, (completed_at - started_at).total_seconds())
    return None


def _calc_pass_rate(total: int, passed: int) -> float:
    if total <= 0:
        return 0.0
    return round((passed / total) * 100.0, 2)


def _for_lists(metrics: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Run metrics without the per-rule coverage detail, which only the run's own page needs."""
    metrics = dict(metrics or {})
    if isinstance(metrics.get("coverage"), dict):
        metrics["coverage"] = {k: v for k, v in metrics["coverage"].items() if k != "endpoints"}
    return metrics


def _result_response(result: TestResult, case: TestCase, endpoint: Optional[ApiEndpoint]) -> TestResultResponse:
    return TestResultResponse(
        id=result.id,
        run_id=result.run_id,
        test_case_id=result.test_case_id,
        test_id_code=case.test_id_code,
        test_name=case.name,
        description=case.description,
        category=case.category,
        method=endpoint.method if endpoint else None,
        path=endpoint.path if endpoint else None,
        source=case.generation_model,
        requires_review=case.requires_review,
        status=result.status,
        failure_category=result.failure_category,
        request_sent_sanitized=result.request_sent_sanitized or {},
        response_status_code=result.response_status_code,
        response_headers_sanitized=result.response_headers_sanitized or {},
        response_body_sanitized=result.response_body_sanitized or {},
        response_time_ms=result.response_time_ms,
        assertion_evidence=result.assertion_evidence or [],
        error_message=result.error_message,
        created_at=result.created_at,
    )


class ExecutionService:
    """Service handling test runs query, detailed inspection, and regression reruns."""

    @staticmethod
    async def list_runs(
        db: AsyncSession,
        project_id: str,
        skip: int = 0,
        limit: int = 50,
        status_filter: Optional[str] = None,
    ) -> PaginatedTestRunsResponse:
        """List test runs for a project with optional status filter."""
        stmt = select(TestRun).where(TestRun.project_id == project_id)
        if status_filter:
            stmt = stmt.where(TestRun.status == status_filter)

        # Count total
        count_stmt = select(func.count()).select_from(stmt.subquery())
        total = (await db.execute(count_stmt)).scalar() or 0

        # Query items
        stmt = stmt.order_by(desc(TestRun.created_at)).offset(skip).limit(limit)
        runs = (await db.execute(stmt)).scalars().all()

        items = [
            TestRunSummaryResponse(
                id=r.id,
                project_id=r.project_id,
                run_uuid=r.run_uuid,
                target_base_url=r.target_base_url,
                status=r.status,
                parent_run_id=r.parent_run_id,
                started_at=r.started_at,
                completed_at=r.completed_at,
                duration_seconds=_calc_duration(r.started_at, r.completed_at),
                total_tests=r.total_tests,
                passed_tests=r.passed_tests,
                failed_tests=r.failed_tests,
                error_tests=r.error_tests,
                pass_rate_pct=_calc_pass_rate(r.total_tests, r.passed_tests),
                summary_metrics=_for_lists(r.summary_metrics),
                created_at=r.created_at,
            )
            for r in runs
        ]

        return PaginatedTestRunsResponse(total=total, items=items)

    @staticmethod
    async def get_run_detail(
        db: AsyncSession,
        project_id: str,
        run_identifier: str,
    ) -> Optional[TestRunDetailResponse]:
        """Fetch test run by DB UUID or run_uuid, loading evaluation and logs."""
        stmt = (
            select(TestRun)
            .where(TestRun.project_id == project_id)
            .where((TestRun.id == run_identifier) | (TestRun.run_uuid == run_identifier))
            .options(
                selectinload(TestRun.evaluation),
                selectinload(TestRun.logs),
            )
        )
        run = (await db.execute(stmt)).scalar_one_or_none()
        if not run:
            return None

        eval_resp = None
        if run.evaluation:
            eval_resp = TestEvaluationResponse.model_validate(run.evaluation)

        # Sort logs by timestamp ascending
        sorted_logs = sorted(run.logs or [], key=lambda l: l.timestamp or utc_now())
        log_responses = [
            ExecutionLogResponse.model_validate(l) for l in sorted_logs[-100:]
        ]

        return TestRunDetailResponse(
            id=run.id,
            project_id=run.project_id,
            run_uuid=run.run_uuid,
            target_base_url=run.target_base_url,
            status=run.status,
            parent_run_id=run.parent_run_id,
            started_at=run.started_at,
            completed_at=run.completed_at,
            duration_seconds=_calc_duration(run.started_at, run.completed_at),
            total_tests=run.total_tests,
            passed_tests=run.passed_tests,
            failed_tests=run.failed_tests,
            error_tests=run.error_tests,
            pass_rate_pct=_calc_pass_rate(run.total_tests, run.passed_tests),
            summary_metrics=run.summary_metrics or {},
            created_at=run.created_at,
            evaluation=eval_resp,
            recent_logs=log_responses,
        )

    @staticmethod
    async def list_run_results(
        db: AsyncSession,
        run_id: str,
        skip: int = 0,
        limit: int = 100,
        status_filter: Optional[str] = None,
        failure_category_filter: Optional[str] = None,
        project_id: Optional[str] = None,
    ) -> PaginatedTestResultsResponse:
        """List individual test results for a run, joined with TestCase metadata."""
        # Find run to support lookup by run_uuid or id
        run_stmt = select(TestRun.id).where((TestRun.id == run_id) | (TestRun.run_uuid == run_id))
        if project_id is not None:
            run_stmt = run_stmt.where(TestRun.project_id == project_id)
        resolved_run_id = (await db.execute(run_stmt)).scalar_one_or_none()
        if not resolved_run_id:
            return PaginatedTestResultsResponse(total=0, items=[])

        stmt = (
            select(TestResult, TestCase, ApiEndpoint)
            .join(TestCase, TestResult.test_case_id == TestCase.id)
            .outerjoin(ApiEndpoint, TestCase.endpoint_id == ApiEndpoint.id)
            .where(TestResult.run_id == resolved_run_id)
        )
        if status_filter:
            stmt = stmt.where(TestResult.status == status_filter)
        if failure_category_filter:
            stmt = stmt.where(TestResult.failure_category == failure_category_filter)

        count_stmt = select(func.count()).select_from(stmt.subquery())
        total = (await db.execute(count_stmt)).scalar() or 0

        stmt = stmt.order_by(TestResult.created_at.asc()).offset(skip).limit(limit)
        rows = (await db.execute(stmt)).all()

        items = [_result_response(*row) for row in rows]
        return PaginatedTestResultsResponse(total=total, items=items)

    @staticmethod
    async def get_result_detail(
        db: AsyncSession,
        result_id: str,
    ) -> Optional[TestResultResponse]:
        """Fetch a single TestResult with its linked TestCase metadata."""
        stmt = (
            select(TestResult, TestCase, ApiEndpoint)
            .join(TestCase, TestResult.test_case_id == TestCase.id)
            .outerjoin(ApiEndpoint, TestCase.endpoint_id == ApiEndpoint.id)
            .where(TestResult.id == result_id)
        )
        row = (await db.execute(stmt)).first()
        return _result_response(*row) if row else None

    @staticmethod
    async def prepare_rerun(
        db: AsyncSession,
        project_id: str,
        run_identifier: str,
        request: TestRunRerunRequest,
    ) -> TestRun:
        """Store a queued rerun of an earlier run. Raises ValueError when there is nothing to rerun."""
        source = (await db.execute(
            select(TestRun)
            .where(TestRun.project_id == project_id)
            .where((TestRun.id == run_identifier) | (TestRun.run_uuid == run_identifier))
        )).scalar_one_or_none()
        if not source:
            raise ValueError(f"Source test run '{run_identifier}' not found in project '{project_id}'.")
        if (source.summary_metrics or {}).get("used_credential") and not request.auth_token_override:
            # Credentials are never stored. Without one, every protected endpoint would look broken.
            raise ValueError("This run used a credential, which is not stored. Send it again to rerun.")
        rows = await ExecutionService._rows_to_rerun(db, source.id, request.failed_only)
        if not rows:
            raise ValueError("No failed tests found to rerun in this test run." if request.failed_only
                             else "No test cases found in this test run to rerun.")
        endpoints = list({e.id: e for _, e in rows}.values())
        return await create_run(db, project_id, endpoints, request.target_base_url or source.target_base_url,
                                parent_run_id=source.id, prefix="rerun")

    @staticmethod
    async def _rows_to_rerun(db: AsyncSession, source_run_id: str, failed_only: bool) -> List[Any]:
        stmt = (
            select(TestCase, ApiEndpoint)
            .join(TestResult, TestResult.test_case_id == TestCase.id)
            .join(ApiEndpoint, TestCase.endpoint_id == ApiEndpoint.id)
            .where(TestResult.run_id == source_run_id)
            .order_by(TestResult.created_at.asc())
        )
        if failed_only:
            stmt = stmt.where(TestResult.status != "passed")
        return list((await db.execute(stmt)).all())

    @staticmethod
    async def execute_rerun(
        db: AsyncSession,
        run: TestRun,
        request: TestRunRerunRequest,
        emit: Optional[Emit] = None,
    ) -> TestRun:
        """Send the source run's tests again, unchanged, and store the results as a new run."""
        run_id = run.id
        log = RunLog(emit)
        scope = (run.summary_metrics or {}).get("scope")
        try:
            run.status, run.started_at = "running", utc_now()
            run.summary_metrics = {"scope": scope, "used_credential": bool(request.auth_token_override)}
            await db.commit()
            rows = await ExecutionService._rows_to_rerun(db, run.parent_run_id, request.failed_only)
            by_endpoint: Dict[str, tuple] = {}
            for case, endpoint in rows:
                by_endpoint.setdefault(endpoint.id, (endpoint, []))[1].append(case)
            log.add(f"[RERUN] Repeating {len(rows)} {'failed ' if request.failed_only else ''}tests against {run.target_base_url}.")

            categories: List[str] = []
            latencies: List[float] = []
            coverage: List[Dict[str, Any]] = []
            skipped: List[Dict[str, str]] = []
            async with TestHarnessExecutor(base_url=run.target_base_url) as executor:
                for position, (endpoint, cases) in enumerate(by_endpoint.values(), 1):
                    if emit:
                        emit("endpoint", {"index": position, "count": len(by_endpoint),
                                          "method": endpoint.method, "path": endpoint.path})
                    resolver = ResourceResolver(executor, await sibling_endpoints(db, endpoint),
                                                request.auth_token_override, log=log.add)
                    await db.commit()
                    tests = [{
                        "test_id_code": c.test_id_code, "name": c.name, "description": c.description or "",
                        "category": c.category, "priority": c.priority, "request_headers": c.request_headers or {},
                        "path_params": c.path_params or {}, "query_params": c.query_params or {},
                        "request_body": c.request_body or {}, "expected_status": c.expected_status,
                        "expected_response_checks": c.expected_response_checks or {},
                        "source_references": c.source_references or [], "requires_review": c.requires_review,
                    } for c in cases]
                    ids = {c.test_id_code: c.id for c in cases}
                    outcome = await run_tests(executor, resolver, endpoint_meta(endpoint), tests, log.add, emit)
                    for sent, result in zip(outcome.sent, outcome.results):
                        category = classify(result).category
                        categories.append(category)
                        latencies.append(result["response_time_ms"])
                        store_result(db, run_id, ids[sent["test_id_code"]], result, category)
                        log.add(f"[RERUN] {sent['test_id_code']}: {'passed' if category == 'none' else category.replace('_', ' ')}")
                    coverage.append(outcome.coverage())
                    skipped += outcome.skipped
                    await db.commit()

            metrics = compute(categories, latencies, coverage=merge_coverage(coverage))
            metrics.update(scope=scope, used_credential=bool(request.auth_token_override), skipped_tests=skipped[:100])
            finish_run(db, run, metrics)
            log.store(db, run_id)
            await db.commit()
            return run
        except asyncio.CancelledError:
            await stop_run(db, run_id, "cancelled", log, "[STOPPED] The run was cancelled.")
            raise
        except TargetNotAllowed as exc:
            await stop_run(db, run_id, "failed", log, f"[ERROR] {exc}")
            raise ValueError(str(exc)) from exc
        except Exception:
            await stop_run(db, run_id, "failed", log, "[ERROR] The run stopped because of an internal error.")
            raise

    @staticmethod
    async def rerun_run(
        db: AsyncSession,
        project_id: str,
        run_identifier: str,
        request: TestRunRerunRequest,
    ) -> TestRun:
        """Rerun an earlier run, optionally only its failed tests, and wait for the result."""
        run = await ExecutionService.prepare_rerun(db, project_id, run_identifier, request)
        return await ExecutionService.execute_rerun(db, run, request)
