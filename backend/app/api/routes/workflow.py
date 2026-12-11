"""
DevPilot AI - Autonomous QA Workflow Routes.
Exposes REST endpoints to trigger multi-step LangGraph test automation DAGs,
monitor execution telemetry, and review 5-way failure taxonomy classifications.
"""

import logging
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from ...db.session import get_db
from ...models.spec import ApiEndpoint
from ...models.test_case import TestCase
from ...models.execution import TestRun, TestResult, ExecutionLog
from ...models.evaluation import TestEvaluation
from ...schemas.workflow import WorkflowExecutionRequest, WorkflowExecutionResponse
from ...agent.graph import run_qa_agent_workflow
from ...db.base import utc_now
from ..dependencies import get_endpoint_in_project, get_project_or_404

logger = logging.getLogger(__name__)

# Every route requires the caller to own (or administer) {project_id}.
router = APIRouter(
    prefix="/projects/{project_id}",
    tags=["Autonomous QA Workflow"],
    dependencies=[Depends(get_project_or_404)],
)


@router.post(
    "/workflows/run",
    response_model=WorkflowExecutionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Execute multi-step LangGraph autonomous QA workflow",
)
async def run_workflow(
    project_id: str,
    request: WorkflowExecutionRequest,
    db: AsyncSession = Depends(get_db),
) -> WorkflowExecutionResponse:
    """
    Launch end-to-end multi-step LangGraph workflow:
    Discovery -> RAG Grounding -> Test Generation -> Contract Validation -> Self-Repair ->
    Isolated HTTPX Execution -> 5-Way Failure Taxonomy Classification -> Reporting.
    """
    # The endpoint must belong to this project (prevents cross-project access).
    endpoint = await get_endpoint_in_project(db, project_id, request.endpoint_id)
    if not endpoint:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Endpoint not found.")

    # Assemble initial state
    initial_state = {
        "project_id": project_id,
        "endpoint_id": request.endpoint_id,
        "target_base_url": request.target_base_url,
        "testing_objective": request.testing_objective,
        "categories": request.categories,
        "auth_token_override": request.auth_token_override,
        "repair_attempts": 0,
        "max_repair_attempts": request.max_repair_attempts,
        "execution_logs": [],
    }

    try:
        final_state = await run_qa_agent_workflow(
            initial_state=initial_state,
            db=db,
        )
    except Exception:
        logger.exception("Workflow execution failed for project %s", project_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Workflow execution failed.",
        )

    # Persist TestRun and TestResult records in DB
    run_uuid = final_state.get("run_uuid", "run-auto")
    metrics = final_state.get("metrics", {})
    taxonomy = metrics.get("taxonomy_breakdown", {})

    test_run = TestRun(
        project_id=project_id,
        run_uuid=run_uuid,
        target_base_url=request.target_base_url,
        status="completed",
        started_at=utc_now(),
        completed_at=utc_now(),
        total_tests=metrics.get("total_tests", 0),
        passed_tests=metrics.get("passed_tests", 0),
        failed_tests=metrics.get("failed_tests", 0),
        error_tests=metrics.get("error_tests", 0),
        summary_metrics=metrics,
    )
    db.add(test_run)
    await db.flush()

    # Persist Evaluation
    test_eval = TestEvaluation(
        run_id=test_run.id,
        structural_validity_rate=metrics.get("structural_validity_rate", 100.0),
        contract_compliance_rate=metrics.get("contract_compliance_rate", 100.0),
        pass_rate=metrics.get("pass_rate", 0.0),
        avg_latency_ms=metrics.get("avg_latency_ms", 0.0),
        p95_latency_ms=metrics.get("p95_latency_ms", 0.0),
    )
    db.add(test_eval)

    # Persist generated test cases and their individual results so runs can be inspected,
    # reported on and re-run later.
    persisted_case_ids: dict = {}
    for tc in final_state.get("validated_tests", []):
        requires_review = bool(tc.get("requires_review", False))
        db_case = TestCase(
            project_id=project_id,
            endpoint_id=endpoint.id,
            test_id_code=tc.get("test_id_code", "TC-UNKNOWN"),
            name=tc.get("name", "Unnamed test"),
            description=tc.get("description"),
            category=tc.get("category", "positive"),
            priority=tc.get("priority", "medium"),
            request_headers=tc.get("request_headers") or {},
            path_params=tc.get("path_params") or {},
            query_params=tc.get("query_params") or {},
            request_body=tc.get("request_body") or {},
            expected_status=tc.get("expected_status", 200),
            expected_response_checks=tc.get("expected_response_checks") or {},
            source_references=tc.get("source_references") or [],
            generation_model=final_state.get("model_used") or "unknown",
            requires_review=requires_review,
            is_approved=not requires_review,
            is_active=True,
        )
        db.add(db_case)
        await db.flush()
        persisted_case_ids.setdefault(db_case.test_id_code, []).append(db_case.id)

    classifications = {c.get("test_id_code"): c for c in final_state.get("failure_classifications", [])}
    for res in final_state.get("execution_results", []):
        code = res.get("test_id_code")
        case_ids = persisted_case_ids.get(code)
        if not case_ids:
            continue
        category = "none" if res.get("is_passed") else classifications.get(code, {}).get("category", "contract_violation")
        if res.get("is_passed"):
            result_status = "passed"
        elif category in ("execution_error", "infrastructure_failure"):
            result_status = "error"
        else:
            result_status = "failed"
        body = res.get("response_body")
        db.add(
            TestResult(
                run_id=test_run.id,
                test_case_id=case_ids.pop(0),
                status=result_status,
                failure_category=category,
                request_sent_sanitized=res.get("request_sent") or {},
                response_status_code=res.get("actual_status"),
                response_headers_sanitized=res.get("response_headers") or {},
                response_body_sanitized=body if isinstance(body, (dict, list)) else {"raw": body},
                response_time_ms=res.get("response_time_ms") or 0.0,
                assertion_evidence=res.get("assertion_evidence") or [],
                error_message=res.get("error_message"),
            )
        )

    # Persist Execution Logs
    for log_line in final_state.get("execution_logs", []):
        db.add(ExecutionLog(run_id=test_run.id, log_level="INFO", message=log_line))

    await db.commit()

    return WorkflowExecutionResponse(
        run_uuid=run_uuid,
        project_id=project_id,
        endpoint_id=request.endpoint_id,
        workflow_status=final_state.get("workflow_status", "completed"),
        status_message=final_state.get("status_message", "Completed"),
        total_tests_generated=len(final_state.get("raw_generated_tests", [])),
        total_tests_executed=len(final_state.get("execution_results", [])),
        metrics=metrics,
        taxonomy_breakdown=taxonomy,
        execution_logs=final_state.get("execution_logs", []),
        execution_results=final_state.get("execution_results", []),
    )
