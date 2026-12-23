"""
DevPilot AI - LangGraph QA workflow for one endpoint.

    discover -> generate -> validate -> cover -> execute -> evaluate -> persist
                   ^            |
                   +-- repair <-+   (while the model still has attempts left)

The model proposes tests; everything after that is deterministic. Tests that contradict the
contract go back to the model with the exact errors. The cover step then finds the contract
rules no test checks and adds a test for each, so the result never depends on what the model
happened to think of, or on whether it answered at all.
"""

import logging
import uuid
from typing import Any, Dict, List, Optional

from langgraph.graph import END, StateGraph

from ..llm.base import LLMProviderError
from ..llm.parsing import UnusableReply, parse_test_cases
from ..validation.coverage import contract_from_meta, fill_gaps
from .executor import TestHarnessExecutor
from .metrics import classify, compute, merge_coverage, unique_codes
from .resources import ResourceResolver
from .runner import EndpointOutcome, run_tests
from .state import QAWorkflowState
from .tools import generate_test_cases, get_api_schema, search_qa_knowledge, validate_test_cases

logger = logging.getLogger(__name__)

DEFAULT_CATEGORIES = ["positive", "negative", "boundary", "security", "regression"]


class _Log(list):
    """The run's log lines. Each new line is also sent to whoever is watching the run."""

    def __init__(self, state: QAWorkflowState) -> None:
        super().__init__(state.get("execution_logs", []))
        self._emit = state.get("_emit")

    def append(self, line: str) -> None:
        super().append(line)
        if self._emit:
            self._emit("log", {"message": line})


# ---------------------------------------------------------
# Node Functions
# ---------------------------------------------------------

async def discover_node(state: QAWorkflowState) -> Dict[str, Any]:
    """Node 1: Inspects endpoint contract and retrieves RAG grounding context."""
    db = state.get("_db")
    log = _Log(state)

    if db is not None:
        meta = state.get("endpoint_meta") or await get_api_schema(db, state["endpoint_id"])
        log.append(f"[DISCOVERY] Read the contract for {meta['method']} {meta['path']}.")
        rag_info = await search_qa_knowledge(
            db=db,
            project_id=state["project_id"],
            endpoint_path=meta["path"],
            method=meta["method"],
            testing_objective=state.get("testing_objective", "Comprehensive API quality verification"),
            top_k=5,
        )
        rag_context, source_refs = rag_info["prompt_context"], rag_info["source_references"]
        log.append(f"[RAG] Found {len(source_refs)} related rules and bug reports.")
    else:
        meta = state["endpoint_meta"]
        rag_context, source_refs = state.get("rag_context", ""), state.get("source_references", [])
        log.append(f"[DISCOVERY] Read the contract for {meta['method']} {meta['path']}.")

    return {
        "endpoint_meta": meta,
        "rag_context": rag_context,
        "source_references": source_refs,
        "execution_logs": list(log),
        "workflow_status": "discovering",
    }


async def generate_node(state: QAWorkflowState) -> Dict[str, Any]:
    """Node 2: Asks the model for test cases, or for corrections when it is being repaired."""
    log = _Log(state)
    errors = [f"{f.get('test_id_code')}: {', '.join(f.get('errors', []))}" for f in state.get("validation_errors", [])]
    if state.get("generation_problem"):
        errors = [state["generation_problem"]]

    out: Dict[str, Any] = {"raw_generated_tests": [], "generation_problem": "", "workflow_status": "generating"}
    try:
        reply = await generate_test_cases(
            endpoint_meta=state["endpoint_meta"],
            rag_context=state.get("rag_context", ""),
            objective=state.get("testing_objective", ""),
            categories=state.get("categories", DEFAULT_CATEGORIES),
            provider=state.get("_provider"),
            repair_errors=errors,
            previous_output=state.get("raw_reply", ""),
        )
        out.update(raw_reply=reply["raw_text"], model_used=reply["model_used"])
        out["raw_generated_tests"] = parse_test_cases(reply["raw_text"])
        verb = "Corrected" if errors else "Wrote"
        log.append(f"[GENERATION] {verb} {len(out['raw_generated_tests'])} tests with {reply['model_used']}.")
    except UnusableReply as exc:
        out["generation_problem"] = str(exc)
        log.append(f"[GENERATION] The model's answer could not be used. {str(exc)[:200]}")
    except LLMProviderError as exc:
        # Details can hold provider responses, so they stay in the server log.
        logger.warning("Test generation failed: %s", exc)
        out.update(generation_problem="The language model could not be reached.",
                   repair_attempts=state.get("max_repair_attempts", 2))  # asking again won't help
        log.append("[GENERATION] The language model could not be reached.")

    out["execution_logs"] = list(log)
    return out


def validate_node(state: QAWorkflowState) -> Dict[str, Any]:
    """Node 3: Checks generated tests against the contract, keeping the good ones across repairs."""
    log = _Log(state)
    kept = list(state.get("validated_tests", []))
    wanted = set(state.get("categories", DEFAULT_CATEGORIES))
    result = validate_test_cases(raw_test_cases=state.get("raw_generated_tests", []), endpoint_meta=state["endpoint_meta"])

    have = {c["test_id_code"] for c in kept}
    fresh = [c for c in result["valid_cases"] if c["category"] in wanted and c["test_id_code"] not in have]
    failures = result["validation_failures"]
    if state.get("generation_problem") and state.get("validation_errors"):
        failures = state["validation_errors"]  # the repair answer was unusable, so these are still open
    log.append(f"[VALIDATION] {len(fresh)} tests match the contract, {len(failures)} do not.")

    return {
        "validated_tests": kept + fresh,
        "validation_errors": failures,
        "is_contract_valid": not failures and not state.get("generation_problem"),
        "execution_logs": list(log),
        "workflow_status": "validating",
    }


def should_repair_edge(state: QAWorkflowState) -> str:
    """Conditional Edge: Determines whether to trigger self-repair or proceed."""
    if not state.get("is_contract_valid", False) and state.get("repair_attempts", 0) < state.get("max_repair_attempts", 2):
        return "repair"
    return "cover"


def repair_node(state: QAWorkflowState) -> Dict[str, Any]:
    """Node 4: Counts the attempt. The generate node sends the errors back to the model."""
    log = _Log(state)
    attempt = state.get("repair_attempts", 0) + 1
    failures = state.get("validation_errors", [])
    summary = state.get("generation_problem") or "; ".join(
        f"{f.get('test_id_code')}: {', '.join(f.get('errors', []))}" for f in failures)
    log.append(f"[SELF-REPAIR] Attempt {attempt} of {state.get('max_repair_attempts', 2)}. Sending back: {summary[:200]}")
    return {"repair_attempts": attempt, "execution_logs": list(log), "workflow_status": "repairing"}


def cover_node(state: QAWorkflowState) -> Dict[str, Any]:
    """Node 5: Adds a test for every contract rule the generated tests leave unchecked."""
    log = _Log(state)
    meta = state["endpoint_meta"]
    existing = state.get("validated_tests", [])
    extra, unreachable = fill_gaps(contract_from_meta(meta), existing, state.get("categories", DEFAULT_CATEGORIES))
    stem = existing[0]["test_id_code"].rsplit("-", 1)[0] if existing else _code_stem(meta)
    extra = [{**case, "test_id_code": f"{stem}-C{n:02d}"} for n, case in enumerate(extra, 1)]
    if state.get("generation_problem") and not existing:
        log.append("[COVERAGE] Continuing with tests written from the contract alone.")
    log.append(f"[COVERAGE] Added {len(extra)} tests for contract rules nothing checked yet."
               if extra else "[COVERAGE] Every testable contract rule is already checked.")
    tests, _ = unique_codes([*existing, *extra])
    return {
        "validated_tests": tests,
        "gap_tests": len(extra),
        "unreachable_rules": unreachable,
        "execution_logs": list(log),
        "workflow_status": "covering",
    }


def _code_stem(meta: Dict[str, Any]) -> str:
    words = [w for w in meta["path"].split("/") if w and not w.startswith("{")]
    name = "".join(c for c in (words[-1] if words else "ROOT") if c.isalnum()).upper()[:8] or "ROOT"
    return f"TC-{meta['method'][:3]}-{name}"


async def execute_node(state: QAWorkflowState) -> Dict[str, Any]:
    """Node 6: Fills in real IDs and sends the tests to the target."""
    log = _Log(state)
    meta = state["endpoint_meta"]
    tests = state.get("validated_tests", [])
    if state.get("read_only") and meta["method"] not in ("GET", "HEAD", "OPTIONS"):
        raise ValueError(f"{meta['method']} {meta['path']} can change data, and this run is read-only.")
    base_url = state.get("target_base_url", "http://localhost:8000")

    async def send(executor: TestHarnessExecutor) -> EndpointOutcome:
        resolver = state.get("_resolver") or ResourceResolver(
            executor, state.get("api_endpoints") or [meta], state.get("auth_token_override"),
            state.get("path_params"), state.get("read_only", False))
        resolver.log = log.append
        log.append(f"[EXECUTION] Sending {len(tests)} tests to {base_url}.")
        return await run_tests(executor, resolver, meta, tests, log.append, state.get("_emit"))

    if state.get("_executor") is not None:
        outcome = await send(state["_executor"])
    else:
        async with TestHarnessExecutor(base_url=base_url) as executor:
            outcome = await send(executor)

    passed = sum(1 for r in outcome.results if r["is_passed"])
    log.append(f"[EXECUTION] {passed} passed, {len(outcome.results) - passed} did not.")
    return {
        "outcome": outcome,
        "execution_results": outcome.results,
        "executed_tests": outcome.sent,
        "execution_logs": list(log),
        "workflow_status": "executing",
    }


def evaluate_node(state: QAWorkflowState) -> Dict[str, Any]:
    """Node 7: Classifies failures, measures contract coverage and computes metrics."""
    log = _Log(state)
    outcome = state["outcome"]
    results = outcome.results
    verdicts = [classify(r) for r in results]
    coverage = outcome.coverage(state.get("unreachable_rules"))

    rejected = state.get("validation_errors", [])
    metrics = compute([v.category for v in verdicts], [r.get("response_time_ms", 0.0) for r in results],
                      rejected=len(rejected), coverage=merge_coverage([coverage]))
    metrics["skipped_tests"] = outcome.skipped
    metrics["gap_tests"] = state.get("gap_tests", 0)
    if rejected:
        metrics["rejections"] = rejected[:20]

    found = {k: n for k, n in metrics["taxonomy_breakdown"].items() if n and k != "none"}
    summary = ", ".join(f"{n} {k.replace('_', ' ')}" for k, n in found.items()) or "no failures"
    log.append(f"[EVALUATION] {metrics['pass_rate']}% passed, {summary}. "
               f"{coverage['tested']} of {coverage['total']} contract rules tested.")
    return {
        "failure_classifications": [{"test_id_code": r.get("test_id_code"), **vars(v)} for r, v in zip(results, verdicts)],
        "metrics": metrics,
        "execution_logs": list(log),
        "workflow_status": "evaluating",
    }


def persist_node(state: QAWorkflowState) -> Dict[str, Any]:
    """Node 8: Terminal node finalizing workflow results and audit run UUID."""
    return {
        "run_uuid": state.get("run_uuid") or f"run-{uuid.uuid4().hex[:12]}",
        "workflow_status": "completed",
        "status_message": "LangGraph multi-step QA test workflow executed and verified.",
    }


# ---------------------------------------------------------
# StateGraph Assembly
# ---------------------------------------------------------

def create_qa_workflow_graph() -> Any:
    """Build and compile the LangGraph StateGraph."""
    builder = StateGraph(QAWorkflowState)

    builder.add_node("discover", discover_node)
    builder.add_node("generate", generate_node)
    builder.add_node("validate", validate_node)
    builder.add_node("repair", repair_node)
    builder.add_node("cover", cover_node)
    builder.add_node("execute", execute_node)
    builder.add_node("evaluate", evaluate_node)
    builder.add_node("persist", persist_node)

    builder.set_entry_point("discover")
    builder.add_edge("discover", "generate")
    builder.add_edge("generate", "validate")
    builder.add_conditional_edges("validate", should_repair_edge, {"repair": "repair", "cover": "cover"})
    builder.add_edge("repair", "generate")
    builder.add_edge("cover", "execute")
    builder.add_edge("execute", "evaluate")
    builder.add_edge("evaluate", "persist")
    builder.add_edge("persist", END)

    return builder.compile()


_workflow = create_qa_workflow_graph()


async def run_qa_agent_workflow(
    initial_state: QAWorkflowState,
    db: Optional[Any] = None,
    provider: Optional[Any] = None,
    emit: Optional[Any] = None,
    executor: Optional[TestHarnessExecutor] = None,
    resolver: Optional[ResourceResolver] = None,
) -> QAWorkflowState:
    """Run the compiled workflow for one endpoint.

    `emit(event_type, data)` receives log lines and results as they happen. A whole-API run
    passes one `executor` and `resolver` so connections and created resources are shared.
    """
    state_payload = dict(initial_state)
    state_payload.update(_db=db, _provider=provider, _emit=emit, _executor=executor, _resolver=resolver)
    state_payload.setdefault("repair_attempts", 0)
    state_payload.setdefault("max_repair_attempts", 2)
    state_payload.setdefault("execution_logs", [])
    return await _workflow.ainvoke(state_payload, {"recursion_limit": 50})
