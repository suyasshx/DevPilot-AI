"""
DevPilot AI - LangGraph Agent State Definition.
Defines immutable workflow state threaded across LangGraph StateGraph nodes.
"""

from typing import List, Dict, Any, Optional
from typing_extensions import TypedDict


class QAWorkflowState(TypedDict, total=False):
    """Execution state passed through the LangGraph multi-step DAG."""

    # Input parameters
    project_id: str
    endpoint_id: str
    target_base_url: str
    testing_objective: str
    categories: List[str]
    auth_token_override: Optional[str]

    # Discovery & RAG outputs
    endpoint_meta: Dict[str, Any]
    rag_context: str
    source_references: List[str]

    # Every endpoint in the same contract, used to find or create the resources tests need
    api_endpoints: List[Dict[str, Any]]
    path_params: Dict[str, Any]  # IDs the caller wants used, e.g. {"user_id": 7}
    read_only: bool  # only send tests that can't change data

    # Test generation outputs
    raw_generated_tests: List[Dict[str, Any]]
    raw_reply: str  # the model's last answer, shown back to it when it needs correcting
    generation_problem: str  # why the last answer couldn't be used at all
    model_used: str

    # Contract validation & self-repair outputs
    validated_tests: List[Dict[str, Any]]
    validation_errors: List[Dict[str, Any]]
    repair_attempts: int
    max_repair_attempts: int
    is_contract_valid: bool

    # Contract coverage
    gap_tests: int
    unreachable_rules: Dict[str, str]
    outcome: Any  # runner.EndpointOutcome
    executed_tests: List[Dict[str, Any]]  # as sent: with real IDs filled in

    # Execution telemetry
    execution_results: List[Dict[str, Any]]

    # Evaluation & 5-way failure classification
    failure_classifications: List[Dict[str, Any]]
    metrics: Dict[str, Any]

    # Database persistence & audit
    test_run_id: Optional[str]
    run_uuid: Optional[str]
    # Runtime dependencies injected by run_qa_agent_workflow. They must be declared here:
    # LangGraph silently drops state keys that are not part of the schema.
    _db: Optional[Any]
    _provider: Optional[Any]
    _emit: Optional[Any]  # callback(event_type, data) for live progress
    _executor: Optional[Any]  # shared across endpoints in a whole-API run
    _resolver: Optional[Any]

    workflow_status: str  # "discovering", "generating", "validating", "repairing", "covering", "executing", "evaluating", "completed", "failed"
    status_message: str
    execution_logs: List[str]
