"""
DevPilot AI - Run the QA workflow over one or more endpoints and store the results.

The API routes, the demo seeder and the command line all use this one code path.
"""

import asyncio
import logging
import re
import uuid
from datetime import timedelta
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..agent.executor import TargetNotAllowed, TestHarnessExecutor
from ..agent.graph import run_qa_agent_workflow
from ..agent.metrics import classify, compute, merge_coverage, status_of, unique_codes
from ..agent.resources import ResourceResolver
from ..agent.tools import endpoint_meta
from ..db.base import utc_now
from ..llm.prompts import PROMPT_VERSION
from ..models.evaluation import TestEvaluation
from ..models.execution import ExecutionLog, TestResult, TestRun
from ..models.spec import ApiEndpoint
from ..models.test_case import TestCase
from ..schemas.workflow import WorkflowExecutionRequest, WorkflowExecutionResponse, WorkflowOptions

logger = logging.getLogger(__name__)

Emit = Callable[[str, Dict[str, Any]], None]
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


class WorkflowExecutionError(Exception):
    """The agent workflow itself failed (details are logged, not returned)."""


class TargetRefused(WorkflowExecutionError):
    """The request itself can't be carried out: the message says why and is safe to show."""


class RunLog:
    """Collects a run's log lines with their times, and passes them to whoever is watching."""

    def __init__(self, emit: Optional[Emit] = None) -> None:
        self.lines: List[tuple] = []
        self._emit = emit

    def add(self, message: str, announce: bool = True) -> None:
        now = utc_now()
        if self.lines and now <= self.lines[-1][0]:
            now = self.lines[-1][0] + timedelta(microseconds=1)  # keep the order when lines share a timestamp
        self.lines.append((now, message))
        if announce and self._emit:
            self._emit("log", {"message": message})

    def relay(self, event_type: str, data: Dict[str, Any]) -> None:
        """An emit callback that also keeps the log lines."""
        if event_type == "log":
            self.add(data["message"], announce=False)
        if self._emit:
            self._emit(event_type, data)

    def store(self, db: AsyncSession, run_id: str) -> None:
        for at, message in self.lines:
            level = "ERROR" if message.startswith("[ERROR]") else "INFO"
            db.add(ExecutionLog(run_id=run_id, log_level=level, message=message, timestamp=at))


def _endpoint_order(endpoint: ApiEndpoint) -> tuple:
    """Reads and creates first, deletes last, so earlier tests don't lose the data they need."""
    rank = {"GET": 0, "HEAD": 0, "OPTIONS": 0, "POST": 1, "PUT": 3, "PATCH": 3, "DELETE": 4}.get(endpoint.method, 2)
    if rank == 0 and "{" in endpoint.path:
        rank = 2  # single resources after the endpoint that creates them
    return rank, endpoint.path


def describe_scope(endpoints: List[ApiEndpoint]) -> Dict[str, Any]:
    """What a run covers, stored with it so lists can say "POST /orders" or "8 endpoints"."""
    listed = [{"method": e.method, "path": e.path} for e in endpoints]
    label = f"{listed[0]['method']} {listed[0]['path']}" if len(listed) == 1 else f"{len(listed)} endpoints"
    return {"label": label, "endpoints": listed}


async def create_run(db: AsyncSession, project_id: str, endpoints: List[ApiEndpoint], target_base_url: str,
                     parent_run_id: Optional[str] = None, prefix: str = "run") -> TestRun:
    """Store a queued run, so it has an ID to follow before any test is sent."""
    run = TestRun(
        project_id=project_id,
        run_uuid=f"{prefix}-{uuid.uuid4().hex[:12]}",
        target_base_url=target_base_url,
        parent_run_id=parent_run_id,
        status="queued",
        summary_metrics={"scope": describe_scope(endpoints)},
    )
    db.add(run)
    await db.commit()
    return run


async def sibling_endpoints(db: AsyncSession, endpoint: ApiEndpoint) -> List[Dict[str, Any]]:
    """Every endpoint of the same contract: tests may need to create what they read."""
    rows = (await db.execute(select(ApiEndpoint).where(ApiEndpoint.spec_id == endpoint.spec_id))).scalars().all()
    return [endpoint_meta(e) for e in rows]


def store_result(db: AsyncSession, run_id: str, case_id: str, result: Dict[str, Any], category: str) -> None:
    body = result.get("response_body")
    db.add(TestResult(
        run_id=run_id,
        test_case_id=case_id,
        status=status_of(category),
        failure_category=category,
        request_sent_sanitized=result.get("request_sent") or {},
        response_status_code=result.get("actual_status"),
        response_headers_sanitized=result.get("response_headers") or {},
        response_body_sanitized=body if isinstance(body, (dict, list)) else {"raw": body},
        response_time_ms=result.get("response_time_ms") or 0.0,
        assertion_evidence=result.get("assertion_evidence") or [],
        error_message=result.get("error_message"),
    ))


def _set_totals(run: TestRun, metrics: Dict[str, Any]) -> None:
    run.total_tests = metrics["total_tests"]
    run.passed_tests = metrics["passed_tests"]
    run.failed_tests = metrics["failed_tests"]
    run.error_tests = metrics["error_tests"]
    run.summary_metrics = metrics


def finish_run(db: AsyncSession, run: TestRun, metrics: Dict[str, Any]) -> None:
    """Write a completed run's totals and evaluation."""
    run.status = "completed"
    run.completed_at = utc_now()
    _set_totals(run, metrics)
    db.add(TestEvaluation(
        run_id=run.id,
        structural_validity_rate=metrics["structural_validity_rate"],
        contract_compliance_rate=metrics["contract_compliance_rate"],
        pass_rate=metrics["pass_rate"],
        endpoint_coverage_pct=(metrics.get("coverage") or {}).get("percent", 0.0),
        avg_latency_ms=metrics["avg_latency_ms"],
        p95_latency_ms=metrics["p95_latency_ms"],
    ))


async def stop_run(db: AsyncSession, run_id: str, status: str, log: RunLog, message: str) -> None:
    """Mark a run that didn't finish, keeping whatever it had stored."""
    await db.rollback()
    run = await db.get(TestRun, run_id)
    if run is None:
        return  # deleted while it ran (for example an expired demo account)
    log.add(message)
    run.status = status
    run.completed_at = utc_now()
    # Results are stored endpoint by endpoint, so the totals have to cover the ones that finished.
    stored = (await db.execute(
        select(TestResult.failure_category, TestResult.response_time_ms).where(TestResult.run_id == run_id))).all()
    _set_totals(run, {**(run.summary_metrics or {}), **compute([c for c, _ in stored], [ms for _, ms in stored])})
    log.store(db, run_id)
    await db.commit()


async def execute_run(
    db: AsyncSession,
    run: TestRun,
    endpoints: List[ApiEndpoint],
    options: WorkflowOptions,
    credential: Optional[str] = None,
    emit: Optional[Emit] = None,
    provider: Optional[Any] = None,
) -> List[Dict[str, Any]]:
    """Test each endpoint in turn and store the run. Returns the final workflow states.

    Results are committed after every endpoint, so nothing is lost if a long run is stopped.
    """
    log = RunLog(emit)
    run_id, project_id = run.id, run.project_id
    scope = describe_scope(endpoints)
    states: List[Dict[str, Any]] = []
    categories: List[str] = []
    latencies: List[float] = []
    coverage: List[Dict[str, Any]] = []
    totals: Dict[str, Any] = {"rejected": 0, "gap_tests": 0, "skipped_tests": [], "skipped_endpoints": [], "rejections": []}
    used_codes: set = set()
    credential = credential or options.auth_token_override

    try:
        run.status, run.started_at = "running", utc_now()
        run.summary_metrics = {"scope": scope, "used_credential": bool(credential)}
        await db.commit()
        ordered = sorted(endpoints, key=_endpoint_order)
        siblings: Dict[str, List[Dict[str, Any]]] = {}
        for e in ordered:
            if e.spec_id not in siblings:
                siblings[e.spec_id] = await sibling_endpoints(db, e)
        await db.commit()

        async with TestHarnessExecutor(base_url=run.target_base_url) as executor:
            resolvers = {spec: ResourceResolver(executor, metas, credential, options.path_params, options.read_only)
                         for spec, metas in siblings.items()}
            for position, endpoint in enumerate(ordered, 1):
                name = f"{endpoint.method} {endpoint.path}"
                if emit:
                    emit("endpoint", {"index": position, "count": len(ordered), "method": endpoint.method, "path": endpoint.path})
                if len(ordered) > 1:
                    log.add(f"[ENDPOINT] {position} of {len(ordered)}: {name}")
                try:
                    if options.read_only and endpoint.method not in SAFE_METHODS:
                        raise TargetNotAllowed("it can change data, and this run is read-only")
                    executor.check_target(endpoint.path)
                except TargetNotAllowed as exc:
                    if len(ordered) == 1:
                        raise
                    reason = str(exc).removeprefix("Security violation: ")
                    totals["skipped_endpoints"].append({"method": endpoint.method, "path": endpoint.path, "reason": reason})
                    log.add(f"[ENDPOINT] Skipped {name}: {reason}")
                    continue

                meta = endpoint_meta(endpoint, project_id)
                state = await run_qa_agent_workflow(
                    initial_state={
                        "project_id": project_id,
                        "endpoint_id": endpoint.id,
                        "endpoint_meta": meta,
                        "api_endpoints": siblings[endpoint.spec_id],
                        "run_uuid": run.run_uuid,
                        "target_base_url": run.target_base_url,
                        "testing_objective": options.testing_objective,
                        "categories": options.categories,
                        "auth_token_override": credential,
                        "max_repair_attempts": options.max_repair_attempts,
                        "read_only": options.read_only,
                    },
                    db=db,
                    provider=provider,
                    emit=log.relay,
                    executor=executor,
                    resolver=resolvers[endpoint.spec_id],
                )
                states.append(state)
                metrics = state["metrics"]
                coverage += metrics["coverage"]["endpoints"]
                totals["rejected"] += metrics["rejected_tests"]
                totals["gap_tests"] += metrics["gap_tests"]
                totals["skipped_tests"] += metrics["skipped_tests"]
                totals["rejections"] += metrics.get("rejections", [])

                sent, used_codes = unique_codes(state["executed_tests"], used_codes)
                for case, result in zip(sent, state["execution_results"]):
                    category = classify(result).category
                    categories.append(category)
                    latencies.append(result.get("response_time_ms") or 0.0)
                    result["test_id_code"] = case["test_id_code"]
                    stored = _test_case(project_id, endpoint.id, case, state.get("model_used"))
                    db.add(stored)
                    await db.flush()
                    store_result(db, run_id, stored.id, result, category)
                await db.commit()

        if not states:
            raise TargetNotAllowed(f"No endpoint could be tested: {totals['skipped_endpoints'][0]['reason']}")
        metrics = compute(categories, latencies, totals["rejected"], merge_coverage(coverage))
        metrics.update(scope=scope, used_credential=bool(credential), gap_tests=totals["gap_tests"], skipped_tests=totals["skipped_tests"][:100],
                       skipped_endpoints=totals["skipped_endpoints"], rejections=totals["rejections"][:20])
        finish_run(db, run, metrics)
        log.store(db, run_id)
        await db.commit()
        return states
    except asyncio.CancelledError:
        await stop_run(db, run_id, "cancelled", log, "[STOPPED] The run was cancelled.")
        raise
    except TargetNotAllowed as exc:
        await stop_run(db, run_id, "failed", log, f"[ERROR] {exc}")
        raise TargetRefused(str(exc)) from exc
    except Exception as exc:
        logger.exception("Workflow execution failed for project %s", project_id)
        await stop_run(db, run_id, "failed", log, "[ERROR] The run stopped because of an internal error.")
        raise WorkflowExecutionError("Workflow execution failed.") from exc


def _test_case(project_id: str, endpoint_id: str, case: Dict[str, Any], model: Optional[str]) -> TestCase:
    review = bool(case.get("requires_review", False))
    from_contract = bool(re.search(r"-C\d+(-\d+)?$", case["test_id_code"]))
    return TestCase(
        project_id=project_id,
        endpoint_id=endpoint_id,
        test_id_code=case["test_id_code"],
        name=str(case.get("name") or "Unnamed test")[:255],
        description=case.get("description"),
        category=case.get("category", "positive"),
        priority=case.get("priority", "medium"),
        request_headers=case.get("request_headers") or {},
        path_params=case.get("path_params") or {},
        query_params=case.get("query_params") or {},
        request_body=case.get("request_body") or {},
        expected_status=case.get("expected_status", 200),
        expected_response_checks=case.get("expected_response_checks") or {},
        source_references=case.get("source_references") or [],
        generation_model="contract-coverage" if from_contract else (model or "unknown"),
        prompt_version=PROMPT_VERSION,
        requires_review=review,
        is_approved=not review,
        is_active=True,
    )


async def execute_workflow(
    db: AsyncSession,
    project_id: str,
    endpoint: ApiEndpoint,
    request: WorkflowExecutionRequest,
    auth_token_override: Optional[str] = None,
) -> WorkflowExecutionResponse:
    """Test one endpoint and wait for the result."""
    run = await create_run(db, project_id, [endpoint], request.target_base_url)
    states = await execute_run(db, run, [endpoint], request, auth_token_override)
    state = states[0]
    metrics = run.summary_metrics
    return WorkflowExecutionResponse(
        run_uuid=run.run_uuid,
        project_id=project_id,
        endpoint_id=endpoint.id,
        workflow_status=state.get("workflow_status", "completed"),
        status_message=state.get("status_message", "Completed"),
        total_tests_generated=metrics["total_tests"] + metrics["rejected_tests"] + len(metrics["skipped_tests"]),
        total_tests_executed=metrics["total_tests"],
        metrics=metrics,
        taxonomy_breakdown=metrics["taxonomy_breakdown"],
        execution_logs=state.get("execution_logs", []),
        execution_results=state.get("execution_results", []),
    )
