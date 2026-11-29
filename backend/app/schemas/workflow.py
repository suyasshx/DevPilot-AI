"""
DevPilot AI - Workflow Execution Pydantic Schemas.
"""

from typing import List, Dict, Any, Optional
from pydantic import BaseModel, Field, field_validator
from .validators import reject_control_chars, validate_target_url

TEST_CATEGORIES = {"positive", "negative", "boundary", "security", "regression"}


class WorkflowExecutionRequest(BaseModel):
    """Payload to trigger autonomous LangGraph QA workflow for an endpoint."""
    __test__ = False

    endpoint_id: str = Field(..., max_length=36, description="Target endpoint database UUID")
    target_base_url: str = Field(default="http://localhost:8000", max_length=2048, description="Live or test server base URL")
    testing_objective: str = Field(
        default="Perform full autonomous QA validation, boundary check, and defect evaluation.",
        max_length=2000,
        description="Natural language instruction guiding test generation",
    )
    categories: List[str] = Field(
        default=["positive", "negative", "boundary", "security", "regression"],
        min_length=1,
        max_length=5,
        description="Test categories to generate and execute",
    )
    auth_token_override: Optional[str] = Field(default=None, max_length=4096)
    max_repair_attempts: int = Field(default=2, ge=0, le=5)

    @field_validator("target_base_url")
    @classmethod
    def _check_url(cls, v: str) -> str:
        return validate_target_url(v)

    @field_validator("testing_objective")
    @classmethod
    def _check_objective(cls, v: str) -> str:
        return reject_control_chars(v)

    @field_validator("categories")
    @classmethod
    def _check_categories(cls, v: List[str]) -> List[str]:
        unknown = set(v) - TEST_CATEGORIES
        if unknown:
            raise ValueError(f"Unknown categories: {sorted(unknown)}")
        return list(dict.fromkeys(v))


class WorkflowExecutionResponse(BaseModel):
    """Result of an autonomous LangGraph workflow execution run."""
    run_uuid: str
    project_id: str
    endpoint_id: str
    workflow_status: str
    status_message: str
    total_tests_generated: int
    total_tests_executed: int
    metrics: Dict[str, Any]
    taxonomy_breakdown: Dict[str, int]
    execution_logs: List[str]
    execution_results: List[Dict[str, Any]]
