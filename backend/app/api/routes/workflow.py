"""
DevPilot AI - Autonomous QA Workflow Routes.
Exposes REST endpoints to trigger multi-step LangGraph test automation DAGs,
monitor execution telemetry, and review 5-way failure taxonomy classifications.
"""

import logging
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from ...db.session import get_db
from ...schemas.errors import errors
from ...schemas.workflow import WorkflowExecutionRequest, WorkflowExecutionResponse
from ...services.demo_service import demo_target_token_for
from ...services.workflow_service import TargetRefused, WorkflowExecutionError, execute_workflow
from ..dependencies import get_endpoint_in_project, get_project_or_404

logger = logging.getLogger(__name__)

# Every route requires the caller to own (or administer) {project_id}.
router = APIRouter(
    prefix="/projects/{project_id}",
    tags=["Autonomous QA Workflow"],
    dependencies=[Depends(get_project_or_404)],
    responses=errors(404),
)


@router.post(
    "/workflows/run",
    response_model=WorkflowExecutionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Execute multi-step LangGraph autonomous QA workflow",
    responses=errors(400),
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

    try:
        return await execute_workflow(
            db=db,
            project_id=project_id,
            endpoint=endpoint,
            request=request,
            auth_token_override=await demo_target_token_for(request),
        )
    except TargetRefused as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except WorkflowExecutionError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Workflow execution failed.",
        )
